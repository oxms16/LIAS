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
RECORDS=PROJECT/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55'
BASE=RECORDS/'20261114_IIE_SVM\u8054\u5408\u8bc6\u522b24\u6b21\u7ed3\u679c'
COLLECTOR=PROJECT/'experiments/mixed_svm_v3_20261114'
TYPES={'none':'No external stress','cpu':'CPU','cache':'Cache','memory':'Memory'}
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
    measures=[('mixed_type_correct','Correct SVM external type','#397db0'),('internal_confirmed','IIE request-pressure confirmation','#d8903b'),('both_sources_and_type_correct','Both states and type correct','#458c67')]
    for j,(key,title,color) in enumerate(measures):
        values=[r[key]/r['mixed_samples']*100 for r in mixed_stats];bars=ax.bar(np.arange(3)+(j-1)*.24,values,width=.22,label=title,color=color)
        for bar,value,r in zip(bars,values,mixed_stats):ax.text(bar.get_x()+bar.get_width()/2,value+1.5,f'{r[key]}/165\n{value:.1f}%',ha='center',va='bottom',fontsize=9)
    ax.set_xticks(range(3),['Request growth + CPU contention','Request growth + cache contention','Request growth + memory contention']);ax.set_ylabel('Valid overlap observations (%)');ax.set_ylim(0,119);ax.grid(axis='y',alpha=.17)
    fig.suptitle('All onsets detected; persistent overlap states differ',fontsize=17,weight='bold',y=.99)
    fig.text(.5,.88,'Three seeds per group, 165 overlap observations; fixed 3 cores/8 ways, no resource actions.',ha='center',color='#46596b')
    handles,labels=ax.get_legend_handles_labels();fig.legend(handles,labels,ncol=3,loc='lower center',bbox_to_anchor=(.5,.02),frameon=False,fontsize=9)
    export(fig,'01_mixed_overlap_outputs')
    fig,axes=plt.subplots(4,3,figsize=(13.3,10.0),sharex='col');fig.subplots_adjust(top=.88,bottom=.07,left=.085,right=.985,hspace=.28,wspace=.25)
    for col,ext in enumerate(['cpu','cache','memory']):
        c=next(c for c in cases if c['group']=='mixed' and c['external']==ext and c['seed']==2802);d=root/c['id'];r=read(d/'summary.json')
        roi=r['roi_seconds'];fs=[f for f in lines(d/'frames.jsonl') if 'signals' in f];ps=read(d/'predictions.json');reports=read(d/'reports.json');events=read(d/'driver_events.json')
        axes[0,col].plot([q['observed_seconds']-roi for q in reports],[q['p99_ms'] for q in reports],color='#374b60',lw=1.2)
        axes[0,col].set_yscale('log');axes[0,col].set_title('Request growth + '+TYPES[ext]+' contention',pad=12)
        axes[1,col].plot([f['end_seconds']-roi for f in fs],[f['signals'].get('iie',np.nan) for f in fs],color='#278a72',lw=1.4)
        axes[1,col].axhline(r['tau'],ls='--',color='#b84f4b',lw=1,label='τ')
        axes[2,col].step([q['end_seconds']-roi for q in ps],[q['prediction'] for q in ps],where='post',color='#397db0',lw=1.25)
        truthtype={'cpu':1,'cache':2,'memory':3}[ext]
        axes[2,col].step([0,r['pressure_ready_seconds']-roi,r['pressure_stop_seconds']-roi,240],[0,truthtype,0,0],where='post',ls='--',color='#777777',lw=1,label='Actual external stress')
        axes[2,col].set_yticks([0,1,2,3],['Normal','CPU','Cache','Memory']);axes[2,col].set_ylim(-.2,3.3)
        axes[3,col].step([f['observed_seconds']-roi for f in fs],[int(f['shadow']['would_request_classifier']) for f in fs],where='post',color='#458c67',lw=1.4)
        axes[3,col].set_yticks([0,1],['Disabled','Enabled']);axes[3,col].set_ylim(-.15,1.2)
        for row in range(4):
            a=axes[row,col];a.axvspan(r['pressure_ready_seconds']-roi,r['pressure_stop_seconds']-roi,color='#f1b35d',alpha=.17)
            for event in events:
                if event['role'] in ['traffic_up','traffic_down']:a.axvline(event['observed_seconds']-roi,color='#397db0',ls='--',lw=.9,alpha=.8)
            a.set_xlim(40,240);a.grid(alpha=.16)
        axes[3,col].set_xlabel('Seconds since measurement start')
    for row,label in enumerate(['Periodic P99 (ms)\nlog scale','IIE and tau','SVM diagnostic class\ngray dashed: true class','External path\nshadow routing only']):axes[row,0].set_ylabel(label)
    fig.suptitle('Classification, IIE and routing on the same trace',fontsize=17,weight='bold',y=.985)
    fig.text(.5,.933,'Predetermined seed 2802: blue dashed lines mark QPS changes; orange marks active stress; no resource actions.',ha='center',color='#46596b',fontsize=11)
    axes[1,0].legend(loc='upper right',frameon=False);export(fig,'02_mixed_trace_examples')

    lines_out=['# IIE and frozen SVM: 24 mixed-source recognition runs','',
        '**All 12 request increases were confirmed by IIE, and all 18 external-stress onsets enabled the joint external-pressure path. Persistent states and exact class labels during overlap were not always correct.**','',
        f"24/24 completed, job `{remote['job']}`, approximately {remote['duration_minutes']:.1f} minutes. All 5,184,000 planned requests completed: 5733 SVM diagnostic inputs, 5287 formula frames and 13091 raw perf intervals. The 33 source/model identities, raw counts, formulas/routing, request clocks and CPU/CAT/PID/PMU restoration passed verification. All 5733 inputs also match the original sklearn 1.8 model; maximum decision-value error is approximately {official['maximum_decision_error']:.2e}. No models were trained or replaced.",'',
        '## Onset detection and persistent-state accuracy','',
        'First, detect the two input changes: request growth at 60 s and external stress at 90 s. IIE detects growth, then the joint EIE/A/IIE rules enable the external path. One-to-one matching of new confirmation edges within the predeclared 15 s windows gives request 12/12 and external-path 18/18, with no unknown positive windows. IIE delays are 3.44-4.04 s (median 3.72); external shadow-path delays are 3.51-4.50 s (median 3.84).','',
        'Second, assess whether both states and the external-stress type remain correct during overlap. CPU, cache and memory mixtures behave differently; onset-detection rates cannot substitute for this assessment.','',
        '| Overlap intervals | Correct SVM external type | IIE request-pressure confirmation | Both states and type correct |','|---|---:|---:|---:|']
    for r in mixed_stats:lines_out.append('| Request growth + '+TYPES[r['external']]+' | '+' | '.join(f"{r[k]}/165（{r[k]/165*100:.2f}%）" for k in ['mixed_type_correct','internal_confirmed','both_sources_and_type_correct'])+' |')
    lines_out+=['',f'![Overlap scoring results]({(review/"01_mixed_overlap_outputs.png").as_posix()})','',
        'Each group has three new seeds with 55 valid overlap intervals each, totaling 165 correlated observations rather than 165 independent experiments. Joint unknown counts are zero. CPU mixtures did detect the request increase at 60 s in all runs; CPU contention at 90 s subsequently lowers IIE below tau, preventing persistent high-load confirmation.','',
        'In cache mixtures, IIE remains confirmed and SVM assigns an external class in 165/165 observations, but 52 cache inputs are classified as memory. Both-source presence is 165/165, while both-source and exact-type correctness is 113/165. Both measures are 165/165 for memory mixtures.','',
        'Cache-mixture type correctness by seed is 2801:32/55, 2802:28/55 and 2803:53/55. CPU and memory type correctness is 55/55 for every seed; concurrent IIE confirmation under CPU stress is 0/55 for every seed.','',
        f'![Three predetermined examples]({(review/"02_mixed_trace_examples.png").as_posix()})','',
        'The figure uses the predetermined middle seed 2802. Rows show latency, IIE/tau, SVM/true external type, and external-path eligibility. Orange marks active stress. Under CPU stress, IIE first rises with requests, then falls during contention, and rises again after stress removal while QPS stays high.','',
        '## External-only and mixed-stress classification','',
        '| External type | Correct during external-only stress | Correct during request/stress overlap |','|---|---:|---:|']
    for r in mixed_stats:lines_out.append(f"| {TYPES[r['external']]} | {r['pure_type_correct']}/{r['pure_samples']}（100%） | {r['mixed_type_correct']}/165（{r['mixed_type_correct']/165*100:.2f}%） |")
    lines_out+=['',
        'All CPU/cache/memory external-only intervals have correct type predictions. Cache mixtures have 52 cache-to-memory errors, rather than no-stress predictions. These remain class errors, but both classes request LLC under the resource mapping; the errors do not establish 52 wrong resource directions. This batch executes no actions.','',
        'The following SVM scores cover all preselected windows in eight input groups, including before, during and after stress, so denominators differ from active-stress-only scores.','',
        '| Input | Correct/inputs | Accuracy |','|---|---:|---:|']
    group_labels={('normal','none'):'Normal',('traffic','none'):'Request changes only'}
    for g in s['groups']:
        label=group_labels.get((g['group'],g['external']),('Requests + ' if g['group']=='mixed' else 'Only ')+TYPES[g['external']])
        n=sum(g['confusion'][i][i] for i in range(4));lines_out.append(f"| {label} | {n}/{g['samples']} | {g['accuracy']*100:.2f}% |")
    lines_out+=['',
        '## Joint-path gating and diagnostic false positives','',
        'All 18 external onsets have new joint-path edges, without additional edges under 15 s matching. For CPU-only stress EIE detects 2/3 and A the other 1/3; for CPU mixtures EIE detects 0/3 and A 3/3; for memory mixtures EIE detects 1/3 and A 3/3. Both external signals and the IIE routing rules contribute.','',
        'A short confirmed edge can provide a classification opportunity; the path need not stay enabled for the full 60 s stress period. Per-second correct-type/closed-path counts are not onset miss rates; actual event edges are scored here.','',
        'The 18 path activations last 2-5 frames. Each follows three complete consecutive post-onset threshold exceedances by EIE or A, with the third confirmation on the activation frame: all 18/18 pass source-signal confirmation checks.','',
        'The generic strict scorer reports 0/18 shadow-path detections plus 18 FP and 18 FN because it requires a new edge on or after the third active frame, whereas a new edge exists only on the first frame. Applying this additional confirmation to an already-confirmed composite path structurally rejects all edges. That score does not describe 18 actual missed activations. Original files are retained with a separate edge audit. Strict IIE/EIE/A scores remain TP/FP/FN=12/3/0, 11/18/7 and 16/0/2.','',
        '| Observations without controlled external stress | SVM stress predictions | Shadow external-path eligibility |','|---|---:|---:|',
        '| High-QPS request-only intervals | 138/344（40.12%） | 0/344 |',
        '| Post-stress mixed intervals with high QPS | 135/224（60.27%） | 0/224 |','',
        'SVM outputs alone do not identify pressure sources reliably. Under controlled source labels these diagnostic outputs are external false positives, but the joint rules keep the external path closed. These are shadow results, not measured zero false actions. All 539 pure-normal inputs are classified normal, without IIE or external-path confirmations.','',
        'Each of three CPU-mixture runs has one IIE reconfirmation after stress removal while QPS remains 1800. CPU contention had lowered IIE, which then rises again. These three unmatched edges have no new request-growth event, but do not represent alarms under low request load. They are retained.','',
        '## Differences from the earlier 48 runs','',
        'Earlier classification used fixed QPS/resource configurations. Here QPS changes while allocation stays at 3 cores/8 ways; 1800 QPS/3 cores differs from the training configuration of 1800/4 cores. Collection changes from ten RF events to 30 joint events, and PMU multiplexing temporarily changes from 4 ms to 1 ms. Models, ten-feature representation and thresholds are retained, but cross-batch score differences cannot be attributed to one factor.','',
        'External-only and mixed groups share collection/resource settings within this batch, enabling comparison of cache-type changes. All high-latency runs, misclassifications and request-only stress predictions are retained. The complete 15/30 s and actual-edge/strict-three-frame scores are preserved; the composite-path scoring issue and source confirmations are documented separately.','',
        '## Follow-up validation','',
        'The request-growth and external-onset paths support proceeding to small real on-demand SVM integration checks on request-only and three mixed inputs before defining a new B/I/C comparison. Check R10 transitions, class-zero handling, CPU contention and whether cache/memory confusion changes actual resource direction.','',
        'If continuous source-presence states are required, retention of previously confirmed request information under CPU contention needs separate treatment. The actual request-onset detections remain valid. No state-retention rule is changed here.','',
        'This fixed-resource batch has zero new post-alarm classification calls and zero resource actions. Correct shadow routing does not establish fresh post-alarm sampling, actuation or latency benefits; same-frame diagnostic inputs are not new on-demand samples.','',
        '## Complete records','',
        f'- [Independent analysis recomputation]({(BASE/"recomputed_analysis/summary.json").as_posix()}); [Original SVM per-input verification]({(BASE/"official_model_verified.json").as_posix()}).',
        f'- [Mixed-state statistics]({(review/"mixed_states.csv").as_posix()}); [False positives and routing by phase]({(review/"by_context.csv").as_posix()}); [Event statistics]({(review/"event_summary.csv").as_posix()}).',
        f'- [Composite-path scoring audit]({(review/"gate_scoring_audit.json").as_posix()}).',
        f'- [Raw data]({root.as_posix()}); [Full review files]({(review/"review.json").as_posix()}).',
        'Original archive SHA256: `369d86de0b260bd28fa8d7dc947548bf037a45795deb4a267b6cba464870d2f0`.']
    report=RECORDS/'20261114_IIE_SVM\u8054\u5408\u8bc6\u522b24\u6b21\u7ed3\u679c\u89e3\u91ca.md';report.write_text('\n'.join(lines_out)+'\n',encoding='utf-8',newline='\n')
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
