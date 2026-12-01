"""Review fixed24 mixed-source records without changing collector, models or thresholds."""
import csv
import hashlib
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
from sklearn.metrics import confusion_matrix,precision_recall_fscore_support

PROJECT=Path(__file__).resolve().parents[2]
RECORDS=PROJECT/'revision准备/实验记录'
BASE=RECORDS/'20261114_IIE_SVM联合识别24次结果'
COLLECTOR=PROJECT/'experiments/mixed_svm_v3_20261114'
TYPES={'none':'无外压','cpu':'CPU','cache':'缓存','memory':'内存'}
read=lambda p:json.loads(p.read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
def lines(p):return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()]
def table(p,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def main():
    root=BASE/'original/original_job/data';analysis=root/'analysis';s=read(analysis/'summary.json')
    official=read(BASE/'official_model_verified.json');assert official['passed'] and official['official_model_verified'] and official['samples']==5733
    remote=read(BASE/'original/remote_review/remote_validation.json')
    assert read(root/'read_only_audit.json')==read(BASE/'original/remote_review/post_completion_raw_audit.json')
    for p in analysis.iterdir():
        if p.is_file():assert sha(p)==sha(BASE/'recomputed_analysis'/p.name)
    identity=read(root/'manifest.json')['source_identities'];assert len(identity['new_sources'])==33
    assert all(sha(COLLECTOR/n)==h for n,h in identity['new_sources'].items())
    assert official['source_identities']==identity and not official['training_on_new_data']
    assert s['actual_alarm_calls']==s['actions']==0 and len(s['runs'])==24
    cases=read(root/'protocol.json')['cases'];by_id={c['id']:c for c in cases}
    assert {c['seed'] for c in cases}=={2801,2802,2803}
    with (analysis/'diagnostic_observations.csv').open(encoding='utf-8-sig',newline='') as f:obs=list(csv.DictReader(f))
    for r in obs:
        for key in ['seed','frame_id']:r[key]=int(r[key])
        for key in ['begin_seconds','end_seconds']:r[key]=float(r[key])
        for key in ['traffic_label','external_label']:r[key]=int(r[key]) if r[key] else None
        for key in ['traffic','scored','shadow_permission']:r[key]=r[key]=='True'
        r['iie_state']=True if r['iie_state']=='True' else False if r['iie_state']=='False' else None
        r['svm_prediction']=int(r['svm_prediction'])
    assert len(obs)==5733
    selected=[r for r in obs if r['scored']]
    for group in s['groups']:
        rows=[r for r in selected if (r['group'],r['external'])==(group['group'],group['external'])]
        y=[r['external_label'] for r in rows];pred=[r['svm_prediction'] for r in rows]
        assert confusion_matrix(y,pred,labels=[0,1,2,3]).tolist()==group['confusion']
        p,re,f1,_=precision_recall_fscore_support(y,pred,labels=[0,1,2,3],zero_division=0)
        for key,values in [('precision',p),('recall',re),('F1',f1)]:assert np.allclose(group[key],values,rtol=1e-12,atol=1e-12)
    review=BASE/'review';review.mkdir(exist_ok=True)
    event_summary=[]
    for channel in ['IIE','original10','stall2_per_instruction','shadow_permission']:
        for group,ext in sorted({(r['group'],r['external']) for r in s['runs']}):
            rows=[r for r in s['event_scores'] if (r['channel'],r['group'],r['external'])==(channel,group,ext)]
            event_summary.append(dict(channel=channel,group=group,external=ext,TP=sum(r['actual_TP'] for r in rows),
                FP=sum(r['actual_FP'] for r in rows),FN=sum(r['actual_FN'] for r in rows),unknown=sum(r['unknown_positive_events'] for r in rows),
                strict_TP=sum(r['strict_TP'] for r in rows),strict_FP=sum(r['strict_FP'] for r in rows),strict_FN=sum(r['strict_FN'] for r in rows),
                negative_windows=sum(r['valid_negative_windows'] for r in rows),false_positive_windows=sum(r['false_alarm_windows'] for r in rows)))
    ii=[r for r in s['event_scores'] if r['channel']=='IIE'];gate=[r for r in s['event_scores'] if r['channel']=='shadow_permission']
    assert sum(r['actual_TP'] for r in ii)==12 and sum(r['actual_FN'] for r in ii)==0
    assert sum(r['actual_TP'] for r in gate)==18 and sum(r['actual_FP'] for r in gate)==sum(r['actual_FN'] for r in gate)==0
    mixed_stats=[];context_stats=[]
    for ext in ['cpu','cache','memory']:
        pure=[r for r in selected if r['group']=='external' and r['external']==ext and r['external_label']!=0]
        mixed=[r for r in selected if r['group']=='mixed' and r['external']==ext and r['traffic_label']==1 and r['external_label']!=0]
        known=[r for r in mixed if r['iie_state'] is not None]
        correct=sum(r['svm_prediction']==r['external_label'] for r in mixed)
        internal=sum(r['iie_state'] is True for r in mixed)
        both_seen=sum(r['iie_state'] is True and r['svm_prediction']!=0 for r in mixed)
        both_exact=sum(r['iie_state'] is True and r['svm_prediction']==r['external_label'] for r in mixed)
        row=dict(external=ext,pure_samples=len(pure),pure_type_correct=sum(r['svm_prediction']==r['external_label'] for r in pure),
            mixed_samples=len(mixed),known_joint_samples=len(known),unknown_joint_samples=len(mixed)-len(known),mixed_type_correct=correct,
            internal_confirmed=internal,both_sources_seen=both_seen,both_sources_and_type_correct=both_exact,
            type_confusion=confusion_matrix([r['external_label'] for r in mixed],[r['svm_prediction'] for r in mixed],labels=[0,1,2,3]).tolist())
        assert len(mixed)==len(known)==165
        original=[r for r in s['joint'] if r['group']=='mixed' and r['external']==ext]
        assert sum(r['both_correct_in_diagnostics'] for r in original)==both_exact
        mixed_stats.append(row)
    assert [r['mixed_type_correct'] for r in mixed_stats]==[165,113,165]
    assert [r['both_sources_and_type_correct'] for r in mixed_stats]==[0,113,165]
    for group,ext in sorted({(r['group'],r['external']) for r in selected}):
        for context in sorted({r['context'] for r in selected if (r['group'],r['external'])==(group,ext)}):
            rows=[r for r in selected if (r['group'],r['external'],r['context'])==(group,ext,context)]
            context_stats.append(dict(group=group,external=ext,context=context,samples=len(rows),
                SVM_pressure_outputs=sum(r['svm_prediction']!=0 for r in rows),SVM_correct=sum(r['svm_prediction']==r['external_label'] for r in rows),
                IIE_confirmed=sum(r['iie_state'] is True for r in rows),IIE_unknown=sum(r['iie_state'] is None for r in rows),
                shadow_permission_frames=sum(r['shadow_permission'] for r in rows)))
    traffic=[r for r in selected if r['group']=='traffic' and r['traffic_label']==1]
    posthigh=[r for r in selected if r['group']=='mixed' and r['context']=='after_withdrawal_high']
    assert (len(traffic),sum(r['svm_prediction']!=0 for r in traffic),sum(r['shadow_permission'] for r in traffic))==(344,138,0)
    assert (len(posthigh),sum(r['svm_prediction']!=0 for r in posthigh),sum(r['shadow_permission'] for r in posthigh))==(224,135,0)
    missed_type=[r for r in selected if r['group']=='mixed' and r['external']=='cache' and r['external_label']==2 and r['svm_prediction']!=2]
    assert len(missed_type)==52 and all(r['svm_prediction']==3 for r in missed_type)
    ii_delays=[d for r in ii for d in r['actual_delays']];gate_delays=[d for r in gate for d in r['actual_delays']]
    # A routing permission is already based on a confirmed detector. The legacy
    # generic strict scorer asks its new edge to occur after three permission
    # frames; a new edge only occurs on the first permission frame. Keep that
    # frozen score and independently audit the actual source confirmation.
    gate_edges=[];episode_lengths=[]
    for c in cases:
        d=root/c['id'];summary=read(d/'summary.json');fs=lines(d/'frames.jsonl');episode=[]
        for index,f in enumerate(fs):
            sh=f.get('shadow',{})
            if sh.get('would_request_classifier'):
                episode.append(f)
                if sh['new_request_edge']:
                    name='stall2_per_instruction' if sh['reason']=='aux_confirmed' else 'original10'
                    source=f['source_detectors'][name];last=fs[index-2:index+1];at=summary['pressure_ready_seconds']
                    assert len(last)==3 and source['new_alarm'] and source['streak']==3
                    assert all(q['begin_seconds']>=at and q['source_detectors'][name]['ready'] and q['source_detectors'][name]['above'] for q in last)
                    assert all(last[j]['begin_seconds']-last[j-1]['end_seconds']<=.05 for j in [1,2])
                    assert 0<=f['observed_seconds']-at<=15
                    gate_edges.append(dict(id=c['id'],source=name,reason=sh['reason'],delay_seconds=f['observed_seconds']-at,
                        full_postevent_source_frames=3,source_new_alarm=True,source_streak=3))
            elif episode:
                episode_lengths.append(len(episode));episode=[]
        if episode:episode_lengths.append(len(episode))
    assert len(gate_edges)==len(episode_lengths)==18
    assert sum(r['strict_TP'] for r in gate)==0
    gate_scoring=dict(actual_entry_TP=18,actual_entry_FP=0,actual_entry_FN=0,source_full_three_frame_confirmations=18,
        legacy_composite_strict_TP=0,legacy_composite_strict_FP=18,legacy_composite_strict_FN=18,
        legacy_composite_strict_applicable=False,
        reason='Legacy generic strict helper requires new_alarm at permission local>=3; composite new_request_edge occurs only on its first permitted frame. This structurally rejects every new permission edge, even a long episode. Underlying detector confirmation is audited separately; frozen analysis is retained unchanged.',
        permission_episode_lengths=episode_lengths,edges=gate_edges,frozen_analysis_modified=False)
    save(review/'gate_scoring_audit.json',gate_scoring)
    result=dict(passed=True,technical=remote,classification_samples=len(selected),mixed_stats=mixed_stats,event_summary=event_summary,context_stats=context_stats,
        IIE_delay_quantiles=np.quantile(ii_delays,[0,.5,1]).tolist(),gate_delay_quantiles=np.quantile(gate_delays,[0,.5,1]).tolist(),
        gate_scoring_audit=gate_scoring,
        official_model_verified=True,original_analysis_exact_match=True,illustration_seed=2802,
        scope='Fixed-resource diagnostics and shadow permissions; onset detection differs from sustained state and exact subtype. No real fresh alarm calls/actions or P99 benefit claimed.')
    save(review/'review.json',result)
    table(review/'mixed_states.csv',mixed_stats);table(review/'event_summary.csv',event_summary);table(review/'by_context.csv',context_stats)

    installed={f.name for f in fm.fontManager.ttflist}
    for name in ['Microsoft YaHei','SimHei','Noto Sans CJK SC']:
        if name in installed:plt.rcParams['font.sans-serif']=[name];break
    plt.rcParams.update({'axes.unicode_minus':False,'pdf.fonttype':42,'font.size':10})
    def export(fig,name):
        for ext in ['png','pdf']:fig.savefig(review/f'{name}.{ext}',dpi=180,bbox_inches='tight')
        plt.close(fig)
    fig,ax=plt.subplots(figsize=(11.5,5.1));fig.subplots_adjust(top=.79,bottom=.23,left=.08,right=.98)
    measures=[('mixed_type_correct','SVM外压类型正确','#397db0'),('internal_confirmed','IIE仍确认请求侧压力','#d8903b'),('both_sources_and_type_correct','两项和外压类型同时正确','#458c67')]
    for j,(key,title,color) in enumerate(measures):
        values=[r[key]/r['mixed_samples']*100 for r in mixed_stats];bars=ax.bar(np.arange(3)+(j-1)*.24,values,width=.22,label=title,color=color)
        for bar,value,r in zip(bars,values,mixed_stats):ax.text(bar.get_x()+bar.get_width()/2,value+1.5,f'{r[key]}/165\n{value:.1f}%',ha='center',va='bottom',fontsize=9)
    ax.set_xticks(range(3),['请求增长＋CPU竞争','请求增长＋缓存竞争','请求增长＋内存竞争']);ax.set_ylabel('占重叠时段有效评分样本（%）');ax.set_ylim(0,119);ax.grid(axis='y',alpha=.17)
    fig.suptitle('进入事件都检出了，持续重叠时的表现仍有区别',fontsize=17,weight='bold',y=.99)
    fig.text(.5,.88,'各组3个新种子，共165个重叠评分样本；固定3核／8路，无资源动作。',ha='center',color='#46596b')
    handles,labels=ax.get_legend_handles_labels();fig.legend(handles,labels,ncol=3,loc='lower center',bbox_to_anchor=(.5,.02),frameon=False,fontsize=9)
    export(fig,'01_混合期间两项输出')
    fig,axes=plt.subplots(4,3,figsize=(13.3,10.0),sharex='col');fig.subplots_adjust(top=.88,bottom=.07,left=.085,right=.985,hspace=.28,wspace=.25)
    for col,ext in enumerate(['cpu','cache','memory']):
        c=next(c for c in cases if c['group']=='mixed' and c['external']==ext and c['seed']==2802);d=root/c['id'];r=read(d/'summary.json')
        roi=r['roi_seconds'];fs=[f for f in lines(d/'frames.jsonl') if 'signals' in f];ps=read(d/'predictions.json');reports=read(d/'reports.json');events=read(d/'driver_events.json')
        axes[0,col].plot([q['observed_seconds']-roi for q in reports],[q['p99_ms'] for q in reports],color='#374b60',lw=1.2)
        axes[0,col].set_yscale('log');axes[0,col].set_title('请求增长＋'+TYPES[ext]+'竞争',pad=12)
        axes[1,col].plot([f['end_seconds']-roi for f in fs],[f['signals'].get('iie',np.nan) for f in fs],color='#278a72',lw=1.4)
        axes[1,col].axhline(r['tau'],ls='--',color='#b84f4b',lw=1,label='τ')
        axes[2,col].step([q['end_seconds']-roi for q in ps],[q['prediction'] for q in ps],where='post',color='#397db0',lw=1.25)
        truthtype={'cpu':1,'cache':2,'memory':3}[ext]
        axes[2,col].step([0,r['pressure_ready_seconds']-roi,r['pressure_stop_seconds']-roi,240],[0,truthtype,0,0],where='post',ls='--',color='#777777',lw=1,label='实际外压')
        axes[2,col].set_yticks([0,1,2,3],['正常','CPU','缓存','内存']);axes[2,col].set_ylim(-.2,3.3)
        axes[3,col].step([f['observed_seconds']-roi for f in fs],[int(f['shadow']['would_request_classifier']) for f in fs],where='post',color='#458c67',lw=1.4)
        axes[3,col].set_yticks([0,1],['关闭','允许']);axes[3,col].set_ylim(-.15,1.2)
        for row in range(4):
            a=axes[row,col];a.axvspan(r['pressure_ready_seconds']-roi,r['pressure_stop_seconds']-roi,color='#f1b35d',alpha=.17)
            for event in events:
                if event['role'] in ['traffic_up','traffic_down']:a.axvline(event['observed_seconds']-roi,color='#397db0',ls='--',lw=.9,alpha=.8)
            a.set_xlim(40,240);a.grid(alpha=.16)
        axes[3,col].set_xlabel('测量开始后的秒数')
    for row,label in enumerate(['周期P99（ms）\n对数坐标','IIE与τ','SVM诊断类别\n灰虚线为真实类别','外压判断入口\n仅影子路由']):axes[row,0].set_ylabel(label)
    fig.suptitle('同一条轨迹上，分类、IIE和入口分别发生了什么',fontsize=17,weight='bold',y=.985)
    fig.text(.5,.933,'固定展示2802：蓝虚线为QPS升高／降低，橙色区间为外压存活；无真实资源动作。',ha='center',color='#46596b',fontsize=11)
    axes[1,0].legend(loc='upper right',frameon=False);export(fig,'02_三个混合轨迹示例')

    lines_out=['# IIE与冻结SVM：24次混合来源识别结果','',
        '**请求增加与外压加入这两类变化都被找到：12次请求上升全部由IIE确认，18次外压加入全部出现联合外压判断入口；但重叠期间的持续判断与具体类别并非全部正确。**','',
        f"24/24完成，作业`{remote['job']}`，约{remote['duration_minutes']:.1f}分钟。测量5184000请求，与计划完全一致；5733份SVM诊断输入、5287个公式帧、13091个原始perf区间。33份源/模型身份、原始计数、公式/路由、请求时钟和CPU/CAT/PID/PMU恢复均通过。全部5733个输入又经原sklearn1.8模型验证，分类一致，决策值最大差约{official['maximum_decision_error']:.2e}。没有训练或替换模型。",'',
        '## 两种不同的问题分开回答','',
        '第一种是“两个变化发生时有没有发现”。60秒请求上升、90秒外压加入，IIE先发现前者，原EIE/A/IIE联合规则随后允许判断外压。这里按实际新确认边沿，在预先固定15秒内一对一匹配：请求12/12、外压入口18/18，正窗未知数均0。IIE延迟3.44—4.04秒，中位3.72；外压影子入口3.51—4.50秒，中位3.84。','',
        '第二种是“两个条件持续存在时，是否每秒都同时输出正确状态和外压类型”。这一步CPU混合、缓存混合、内存混合表现不同，不能用前面的进入事件检出率代替。','',
        '| 重叠时段 | SVM外压类型正确 | IIE仍确认请求侧压力 | 两项且外压类型同时正确 |','|---|---:|---:|---:|']
    for r in mixed_stats:lines_out.append('| 请求增长＋'+TYPES[r['external']]+' | '+' | '.join(f"{r[k]}/165（{r[k]/165*100:.2f}%）" for k in ['mixed_type_correct','internal_confirmed','both_sources_and_type_correct'])+' |')
    lines_out+=['',f'![重叠评分结果]({(review/"01_混合期间两项输出.png").as_posix()})','',
        '每组为三个新种子，各55个完整有效重叠评分区间，合计165个；这不是165场独立实验。三组联合状态未知均为0。CPU混合的0不是没看见60秒的请求上升：三次此前都已经确认；是90秒CPU竞争出现后，IIE被压到τ以下，不能持续代表高请求状态。','',
        '缓存混合时，IIE一直保持请求侧确认，SVM也165/165都输出某种外压类别；其中52个把缓存判成内存，所以“同时发现两类存在”为165/165，而“同时发现且类别准确”为113/165。内存混合这两种口径均165/165。','',
        '按种子看，缓存混合类别正确数为2801:32/55、2802:28/55、2803:53/55；CPU和内存混合的SVM类型三个种子均55/55，CPU的同期IIE三个种子均0/55。','',
        f'![三个固定示例]({(review/"02_三个混合轨迹示例.png").as_posix()})','',
        '图按固定中间种子2802展示，不按效果挑例。第一行是延迟，第二行是IIE与τ，第三行是SVM和真实外压类型，第四行是联合规则是否允许外压判断。橙色是外压存活。CPU列能看到：IIE先随请求升高越线，CPU竞争加入后回落，撤压且QPS仍高时又升回去。','',
        '## 单外压与混合外压的分类','',
        '| 外压类型 | 只有外压时，施压区间判对 | 同时有请求增长时，重叠区间判对 |','|---|---:|---:|']
    for r in mixed_stats:lines_out.append(f"| {TYPES[r['external']]} | {r['pure_type_correct']}/{r['pure_samples']}（100%） | {r['mixed_type_correct']}/165（{r['mixed_type_correct']/165*100:.2f}%） |")
    lines_out+=['',
        '单独CPU、缓存、内存三组的外压区间均判对。混合缓存出现52个“缓存→内存”错误，没有把这52个判成无外压。按来源类别它们仍是错分；原资源映射中缓存和内存都请求LLC，不能把52个类别错误直接当作52次错误资源方向，本批也没有执行动作。','',
        '八类输入全部预选窗口的SVM分类正确率如下；它同时包含加压前、施压中和撤压后的样本，因此与上表只看外压存活的分母不同。','',
        '| 输入 | 分类正确／样本 | 正确率 |','|---|---:|---:|']
    group_labels={('normal','none'):'正常',('traffic','none'):'只有请求变化'}
    for g in s['groups']:
        label=group_labels.get((g['group'],g['external']),('请求＋' if g['group']=='mixed' else '只有')+TYPES[g['external']])
        n=sum(g['confusion'][i][i] for i in range(4));lines_out.append(f"| {label} | {n}/{g['samples']} | {g['accuracy']*100:.2f}% |")
    lines_out+=['',
        '## 入口有没有被挡住，误报有没有传下去','',
        '原联合入口的18次外压进入均出现新放行边沿，15秒匹配下没有额外边沿。单独CPU时，原EIE检出2/3、A检出另1/3；混合CPU时原EIE0/3、A3/3。混合内存时原EIE1/3、A3/3。保留两条外压信号、再结合IIE的规则在本批发挥了作用。','',
        '入口只需短暂确认即可提供一次分类机会，不需要在60秒外压期一直打开。原分析中的“类别正确但入口关闭”的逐秒计数不能直接当作漏检率；这里以进入事件实际边沿检验是否漏掉。','',
        '计分核对：18次入口分别持续2—5帧；逐个回查，在第一次放行前，对应原EIE或A都已在外压加入后的三个完整连续区间中越线，并在放行帧完成第3次确认，因此按实际规则及源信号三帧确认核验均为18/18。','',
        '原通用“严格”计分列对影子入口给出0/18，同时产生18个FP和18个FN。原因是它要求新放行边沿出现在连续放行第3帧或以后，而新边沿按定义只在第1帧出现；将已确认检测器组合出的入口再次套用此函数会结构性拒绝所有边沿，与入口持续多久无关。该列对组合入口不适用，不把它解释成18次实际漏放行。原文件保持不动，单独保存逐边沿核对；IIE、原EIE、A的严格计分仍正常，分别为TP/FP/FN=12/3/0、11/18/7、16/0/2。','',
        '| 无受控外压时的样本 | SVM诊断输出压力类 | 影子路由允许外压判断 |','|---|---:|---:|',
        '| 纯请求组的高QPS时段 | 138/344（40.12%） | 0/344 |',
        '| 三种混合组撤压后、QPS仍高 | 135/224（60.27%） | 0/224 |','',
        '因此不能只靠SVM判别压力来源。按受控程序来源标签，上述分类输出计为外压误报；原联合规则在对应时段没有放行外压判断，显示了过滤误调用的作用。这是影子结果，不是实测零误动作。纯正常组539个评分样本均正常，IIE和影子外压入口均无确认。','',
        'IIE还在三次混合CPU撤压后各出现一次重新确认：QPS此时仍为1800，IIE先前被CPU压低，外压撤回后又升高。它们没有对应新的请求增长，按输入进入事件匹配是3个未匹配边沿；这不等于在没有高请求时误报。事件来源与当时资源需求分开保留，未删除这些边沿。','',
        '## 与此前48次为何不同','',
        '此前重点是固定QPS/资源配置的分类。这次QPS动态改变，资源一直固定3核/8路；1800/3核不是模型原训练的1800/4核，且采集由独立RF十项变为30项联合、CPU PMU轮换由4ms临时改为1ms。模型、十项输入表达和阈值保持，但运行与采集条件不同，不能把跨批分数变化全部归为一个因素。','',
        '同一批内，只有外压与混合外压采用同一采集和资源安排，混合缓存的类型变化有明确对照。所有高延迟、错分、纯请求压力类输出都保留；没有按模型成绩或延迟排除运行。完整15秒/30秒、实际边沿/严格三个完整事件后帧原始统计均保留，组合入口的通用严格计分问题及独立源确认核验另列。','',
        '## 接下来更值得验证什么','',
        '这批已为接入真实闭环提供依据：请求增长和外压进入都有相应入口。下一步可先用纯请求及三种混合做少量真实按需SVM接入验收，再确定新版本B/I/C对照。重点核验R10衔接、SVM0不会经回退造成非预期动作、CPU竞争下的处理，以及缓存/内存错分类是否改变实际资源方向。','',
        '若目标是连续输出两种来源存在状态，CPU竞争下如何保留先前已确认的请求信息值得单独处理；不能为了让图上IIE一直越线而把真实升载事件检出结果抹掉。是否需要这样的状态保留取决于最终控制规则，本轮未改。','',
        '本批固定资源，实际报警后的新分类调用为0、资源动作为0。即使影子入口正确，也没有证明真实新采样、动作或延迟收益已经实现；不把同帧诊断当作报警后新采样，不把本批固定资源P99当成新调度器收益。','',
        '## 完整记录','',
        f'- [原分析精确复算]({(BASE/"recomputed_analysis/summary.json").as_posix()})；[原版SVM逐样本核验]({(BASE/"official_model_verified.json").as_posix()})。',
        f'- [混合状态统计]({(review/"mixed_states.csv").as_posix()})；[分阶段误报和入口]({(review/"by_context.csv").as_posix()})；[事件统计]({(review/"event_summary.csv").as_posix()})。',
        f'- [组合入口计分核对]({(review/"gate_scoring_audit.json").as_posix()})。',
        f'- [原始数据]({root.as_posix()})；[完整复核资料]({(review/"review.json").as_posix()})。',
        '原始归档SHA256：`369d86de0b260bd28fa8d7dc947548bf037a45795deb4a267b6cba464870d2f0`。']
    report=RECORDS/'20261114_IIE_SVM联合识别24次结果解释.md';report.write_text('\n'.join(lines_out)+'\n',encoding='utf-8',newline='\n')
    save(review/'validation.json',dict(material_passport=dict(origin_skill='academic-research-suite/experiment-agent',mode='validate',verification_status='ANALYZED; deterministic raw/inference/metric replays passed, physical experiments not repeated'),
        fallacy_scan_coverage='11/11',fallacy_scan=dict(simpson='All input groups, contexts and class subtypes separated',ecological='Interval percentages not independent repetitions; three seeds shown',
        berkson='All24 runs and predeclared scoring intervals retained',collider='No filtering by accuracy, latency or gate permission',base_rate='Lab windows not production alarm probabilities',
        regression='No best-seed selection; example fixed2802',survivorship='24/24 complete, zero request deviations',look_elsewhere='All eight input conditions and channels retained',
        forking='Frozen33 sources/model/thresholds; onset/state/type metrics separated, no post-test threshold or policy changes',causation='Across-batch acquisition/resource differences disclosed; no offline prediction scheduling benefit',
        reverse='Acknowledged input times precede event evaluation; withdrawal reconfirmations explained separately'),
        original_model_verified_samples=5733,all_analysis_files_identical=True,new_training=False,new_hardware_runs=0))
    save(review/'manifest.json',dict(files={p.name:sha(p) for p in review.iterdir() if p.is_file() and p.name!='manifest.json'},
        source_script_sha256=sha(Path(__file__)),report_sha256=sha(report),original_summary_sha256=sha(analysis/'summary.json')))
    print(json.dumps(dict(passed=True,selected_classification_samples=len(selected),mixed=mixed_stats,report=str(report)),ensure_ascii=False))


if __name__=='__main__':main()
