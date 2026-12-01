"""Local independent array/metric checks and versioned fresh-D result tables."""
import csv
import hashlib
import json
import sys
from pathlib import Path
from statistics import mean,stdev

import numpy as np

HERE=Path(__file__).resolve().parent
RAW=HERE/'completed_raw_20261128'
JOB=RAW/'runs/Fresh_D36_20261128'
sys.path.insert(0,str(RAW/'candidate_source/vendor'))
from rf_inference import FrozenRF
APPS=['masstree','specjbb','login']
DISPLAY={'masstree':'Masstree','specjbb':'Specjbb','login':'Login','xapian':'Xapian','moses':'Moses','img-dnn':'Img-dnn'}
LABELS=['none','cpu','cache','memory']


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,d):Path(p).write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def table(p,rows):
    with Path(p).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def metrics(truth,predicted):
    matrix=np.zeros((4,4),dtype=int);np.add.at(matrix,(truth,predicted),1)
    tp=np.diag(matrix);support=matrix.sum(1);positives=matrix.sum(0)
    recall=np.divide(tp,support,out=np.zeros(4),where=support>0)
    precision=np.divide(tp,positives,out=np.zeros(4),where=positives>0)
    f1=np.divide(2*recall*precision,recall+precision,out=np.zeros(4),where=(recall+precision)>0)
    return {'n':len(truth),'correct':int(tp.sum()),'accuracy':float(tp.sum()/len(truth)),
        'confusion':matrix.tolist(),'recall':recall.tolist(),'precision':precision.tolist(),
        'F1':f1.tolist(),'macro_F1':float(f1.mean()),'balanced_accuracy':float(recall.mean())}


def main():
    audit=read(HERE/'completion_verification.json');transfer=read(HERE/'full_raw_local_transfer_verification.json')
    assert audit['passed'] and transfer['passed']
    paired=read(JOB/'fresh_paired_RF_results.json')['applications']
    all_vectors={app:[] for app in APPS};all_truth={app:[] for app in APPS};all_old={app:[] for app in APPS};all_new={app:[] for app in APPS}
    run_rows=[];class_rows=[];predictions=[];comparison=[];arrays_checked=0
    for phase,n,seeds in [('technical',12,{7451}),('formal',36,{7401,7403,7405})]:
        mapping=read(JOB/phase/'completed_cases.json');assert len(mapping)==n
        for cid,relative in mapping.items():
            folder=JOB/phase/relative;s=read(folder/'summary.json');r=read(folder/'D_result.json')
            assert s['status']=='passed' and read(folder/'audit.json')['passed'] and r['passed']
            assert r['seed'] in seeds and r['ground_truth']==LABELS.index(r['external'])
            assert r['raw_summary_sha256']==sha(folder/'summary.json') and r['raw_audit_sha256']==sha(folder/'audit.json')
            app=r['application'];vectors=[v['input'] for v in r['samples']];truth=[r['ground_truth']]*30
            assert len(vectors)==30
            meta=read(RAW/'candidate_source/models'/app/'model_identity.json')
            assert r['feature_order']==meta['RF_features'] and r['model_sha256']==meta['model_sha256']
            assert sha(RAW/'candidate_source/models'/app/'RF_candidate.joblib')==meta['model_sha256']
            y,prob,_=FrozenRF(RAW/'candidate_source/models'/app/'rf_arrays.npz').infer(vectors)
            assert np.array_equal(y,[v['prediction'] for v in r['samples']])
            assert np.allclose(prob,[v['probabilities'] for v in r['samples']],atol=1e-12,rtol=1e-12)
            arrays_checked+=30
            if phase=='technical':continue
            old,_,_=FrozenRF(RAW/'historical_models'/app/'rf_arrays.npz').infer(vectors)
            historical=metrics(truth,old);adapted=metrics(truth,y)
            run_rows.append({'application':app,'case':cid,'seed':r['seed'],'external':r['external'],
                'n':30,'historical_correct':historical['correct'],'adapted_correct':adapted['correct'],
                'historical_accuracy':historical['accuracy'],'adapted_accuracy':adapted['accuracy'],
                'accuracy_gain_pp':100*(adapted['accuracy']-historical['accuracy']),
                'requests':s['requests'],'LC_P99_ms':s['pooled_p99_ms'],'monitor_valid_fraction':s['monitor_valid_fraction']})
            for item,p in zip(r['samples'],old):
                predictions.append({'application':app,'case':cid,'seed':r['seed'],'external':r['external'],
                    'stream_frame_id':item['stream_frame_id'],'ground_truth':r['ground_truth'],
                    'historical_prediction':int(p),'adapted_prediction':item['prediction']})
            all_vectors[app].extend(vectors);all_truth[app].extend(truth)
            all_old[app].extend(old.astype(int).tolist());all_new[app].extend(y.astype(int).tolist())
    assert arrays_checked==1440 and len(run_rows)==36 and len(predictions)==1080
    detailed={}
    for app in APPS:
        truth=all_truth[app];old=metrics(truth,all_old[app]);new=metrics(truth,all_new[app])
        assert np.bincount(truth,minlength=4).tolist()==[90]*4
        assert old['confusion']==paired[app]['historical']['confusion_matrix']
        assert new['confusion']==paired[app]['adapted']['confusion_matrix']
        for version,data in [('historical',old),('adapted',new)]:
            for key in ['accuracy','macro_F1','balanced_accuracy']:
                assert np.isclose(data[key],paired[app][version][key],atol=1e-14,rtol=1e-14)
        rows=[r for r in run_rows if r['application']==app]
        comparison.append({'application':app,'physical_runs':12,'n':360,
            'historical_correct':old['correct'],'adapted_correct':new['correct'],
            'historical_accuracy':old['accuracy'],'adapted_accuracy':new['accuracy'],
            'accuracy_gain_pp':100*(new['accuracy']-old['accuracy']),
            'historical_macro_F1':old['macro_F1'],'adapted_macro_F1':new['macro_F1'],
            'historical_balanced_accuracy':old['balanced_accuracy'],'adapted_balanced_accuracy':new['balanced_accuracy'],
            'adapted_per_run_accuracy_min':min(r['adapted_accuracy'] for r in rows),
            'adapted_per_run_accuracy_max':max(r['adapted_accuracy'] for r in rows)})
        detailed[app]={'historical':old,'adapted':new}
        for i,label in enumerate(LABELS):
            class_rows.append({'application':app,'class':label,'support':90,
                'historical_recall':old['recall'][i],'adapted_recall':new['recall'][i],
                'historical_precision':old['precision'][i],'adapted_precision':new['precision'][i],
                'historical_F1':old['F1'][i],'adapted_F1':new['F1'][i]})
    seed_rows=[]
    for app in APPS:
        for seed in (7401,7403,7405):
            group=[r for r in run_rows if r['application']==app and r['seed']==seed]
            assert len(group)==4 and {r['external'] for r in group}==set(LABELS)
            seed_rows.append({'application':app,'seed':seed,'physical_runs':4,'n':120,
                'historical_correct':sum(r['historical_correct'] for r in group),
                'adapted_correct':sum(r['adapted_correct'] for r in group),
                'historical_accuracy':sum(r['historical_correct'] for r in group)/120,
                'adapted_accuracy':sum(r['adapted_correct'] for r in group)/120})
        row=next(r for r in comparison if r['application']==app)
        values=[r for r in seed_rows if r['application']==app]
        assert np.isclose(mean(r['adapted_accuracy'] for r in values),row['adapted_accuracy'])
        row['adapted_seed_accuracy_sample_SD']=stdev(r['adapted_accuracy'] for r in values)
        row['historical_seed_accuracy_sample_SD']=stdev(r['historical_accuracy'] for r in values)
    table(HERE/'fresh_D36_comparison.csv',comparison);table(HERE/'fresh_D36_by_run.csv',run_rows)
    table(HERE/'fresh_D36_by_seed.csv',seed_rows)
    table(HERE/'fresh_D36_per_class.csv',class_rows);table(HERE/'fresh_D36_predictions_1080.csv',predictions)
    six=[]
    old_apps=read(HERE.parent/'rf_return_20261122/offline_validation_complete.json')['applications']
    for app in old_apps:
        d=app['primary'];six.append({'application':app['application'],'source':'existing_RF_validation_20261122',
            'physical_runs':app['physical_cases'],'n':d['n'],'correct':d['correct'],'accuracy':d['accuracy'],
            'macro_F1':sum(d['F1'])/4,'balanced_accuracy':sum(d['recall'])/4})
    for row in comparison:
        six.append({'application':row['application'],'source':'adapted_RF_fresh_D36_20261128','physical_runs':12,
            'n':360,'correct':row['adapted_correct'],'accuracy':row['adapted_accuracy'],
            'macro_F1':row['adapted_macro_F1'],'balanced_accuracy':row['adapted_balanced_accuracy']})
    table(HERE/'six_LC_D_versioned_summary.csv',six)
    errors=[p for p in predictions if p['adapted_prediction']!=p['ground_truth']]
    normal_cache=sum({p['ground_truth'],p['adapted_prediction']}=={0,2} for p in errors)
    result={'comparison':comparison,'metrics':detailed,'technical_runs_separate':12,'formal_runs':36,
        'formal_requests':sum(r['requests'] for r in run_rows),'fresh_inputs':1080,
        'remaining_errors':len(errors),'normal_cache_errors':normal_cache,'all_six_versioned':six,'by_seed':seed_rows,
        'scope':'Old/new RF paired on identical fresh physical runs; adjacent frames are not independent repetitions',
        'online_RF_adoption_and_F_retest_not_performed':True,'raw_transfer':transfer}
    save(HERE/'fresh_D36_processed_results.json',result)
    save(HERE/'local_metric_verification.json',{'passed':True,'new_arrays_checked_inputs':1440,
        'old_arrays_checked_fresh_inputs':1080,'all_36_run_metrics_and_3_app_metrics_reproduced':True,
        'original_sklearn_verified_on_server':True,'new_hardware_or_training_runs':False})
    lines=['# D适配RF全新测试结果','',
        '实验于北京时间2026-11-28 18:59:44结束，退出0。技术12/12、正式36/36，均未重试。正式共16,992,008个测量请求，每应用12次物理运行、四类各90个计分输入，共1080个新输入。模型在新测试前冻结，训练/开发/技术/新正式的运行与种子分离。','',
        '## 同一批新输入上的旧、新RF对照','',
        '| 应用 | 历史RF正确/总数 | 适配RF正确/总数 | 历史RF准确率 | 适配RF准确率 | 提高(百分点) | 新Macro-F1 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for d in comparison:
        lines.append(f'| {DISPLAY[d["application"]]} | {d["historical_correct"]}/360 | {d["adapted_correct"]}/360 | {100*d["historical_accuracy"]:.2f}% | {100*d["adapted_accuracy"]:.2f}% | +{d["accuracy_gain_pp"]:.2f} | {d["adapted_macro_F1"]:.4f} |')
    lines += ['',
        '对照中的历史RF也在这次新数据上计分，因此其数值与11月24日旧D36不同。配对结论使用上表，不将两个批次的历史准确率混为同一基线。此前本地100%/92.50%/87.22%是旧数据上的开发回放，本表98.89%/93.89%/82.78%才是适配模型在全新运行上的正式结果。','',
        '每应用训练120条技术批数据（7151，四个物理运行），RF100树/seed42、原十项原始1秒计数不变。当前服务器sklearn1.3兼容权重在新测试前各拟合一次，与本地1.8在旧开发数据上预测一致。新技术7451，新正式7401/7403/7405；压力强度、资源、QPS、计分窗和有效性门槛保持。新、旧RF使用相同输入，未改标签、挑样或按准确率重试。','',
        '## 逐类召回率','',
        '| 应用 | 正常（旧→新） | CPU（旧→新） | 缓存（旧→新） | 内存（旧→新） |',
        '| --- | ---: | ---: | ---: | ---: |']
    for app,d in detailed.items():
        cells=[f'{100*d["historical"]["recall"][i]:.2f}%→{100*d["adapted"]["recall"][i]:.2f}%' for i in range(4)]
        lines.append('| '+DISPLAY[app]+' | '+' | '.join(cells)+' |')
    lines += ['',
        '三个应用的CPU和内存压力输入，新RF均为每类90/90正确。剩余88个错误中87个是正常与缓存压力相互混淆，另1个为Specjbb缓存判内存。Login正常22/90被判缓存、缓存40/90被判正常；正常召回率由旧RF100%降为75.56%，缓存召回率由2.22%升为55.56%。因此总体识别明显改善，但不能写成所有类别都改善或Login已达到高精度。','',
        '逐运行仍有波动：Login的7405种子正常运行14/30正确、缓存运行0/30正确；Specjbb的7405种子缓存运行12/30正确。逐运行和三组种子的结果全部保留，不能把应用汇总准确率当成每次独立运行的保证。fresh_D36_by_seed.csv另列每种子四类合计120个输入的结果；样本标准差只描述三组种子的波动，不将360个相关帧作为独立重复来推断显著性。','',
        '## 六应用现有独立结果（评价规模不同）','',
        '| 应用 | 输入数 | 准确率 | 结果身份 |','| --- | ---: | ---: | --- |']
    for d in six:
        lines.append(f'| {DISPLAY[d["application"]]} | {d["n"]} | {100*d["accuracy"]:.2f}% | {"11月22日既有独立验证" if d["source"].startswith("existing") else "本次适配RF全新D36"} |')
    lines += ['',
        'Xapian既有结果跨多个资源/请求配置；Moses、Img-dnn沿用各自既有独立运行。新增三个应用本次为原模型配置的四类、三种子测试，不能称六应用同批同矩阵，也不计算跨六应用的整体准确率。','',
        '## 审计与数据','',
        '48次原始perf/逐请求延迟审计和固定计分窗复算通过，原audit/D_result均保留。新RF共1440个技术+正式输入、旧RF1080个新正式输入均与原环境sklearn预测/概率一致；本地再次核对数组推理和逐运行/应用统计一致。所有文件、CPU/NUMA/内存/配额、CAT恢复通过，PMU恢复4ms，源/模型身份不变。','',
        '完整回传2205文件、894,907,714字节（约895 MB未压缩），逐文件SHA核验通过；归档392,513,605字节，SHA256为4fe61873cf0beff92999a21746f669112e6c96e2fe07a8b3e0c0cd9f3cca36d3。目录completed_raw_20261128保留逐请求延迟、原始perf、压力见证、配置/源身份、训练来源及全部模型版本。','',
        '表格：fresh_D36_comparison.csv、fresh_D36_by_run.csv、fresh_D36_by_seed.csv、fresh_D36_per_class.csv、fresh_D36_predictions_1080.csv、six_LC_D_versioned_summary.csv。机器可读汇总fresh_D36_processed_results.json。复核依据completion_verification.json、full_raw_local_transfer_verification.json、local_metric_verification.json。','',
        '## 版本与后续','',
        '本次完成的是D适配权重的独立验证，已有历史模型、旧D、F和真实BE结果不改标。若后续将适配权重接入最终在线版本，应复核/重测对应三个LC的F；当前未开始新的F或进一步调参。剩余识别问题应优先研究正常与缓存压力的区分，并使用独立训练数据与后续新测试验证，不能在这批正式测试上继续调到满意为止。论文、英文和图表未改。']
    (HERE/'正式D36结果与数据处理_20261128.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({'comparison':comparison,'formal_requests':result['formal_requests'],
        'remaining_errors':len(errors),'normal_cache_errors':normal_cache,'local_checks_passed':True}))


if __name__=='__main__':main()
