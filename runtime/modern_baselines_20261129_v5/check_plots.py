"""Synthetic end-to-end figure schema check; output is conspicuously watermarked."""
from pathlib import Path
from plot_results import render,APPS,SCENARIOS,METHODS

def main():
    rows=[]
    for app in APPS:
        for scenario in SCENARIOS:
            for index,method in enumerate(METHODS):
                periods=[dict(end_seconds=120+t,p99_ms=5+index+t%7,begin_seconds=119+t) for t in range(1,301)]
                rows.append(dict(case=dict(application=app,scenario=scenario,method=method,qos_ms=10,
                     initial_cores=3,initial_ways=8,measurement_seconds=300),
                     summary=dict(measurement_origin_seconds=120),
                     metrics=dict(periods=periods,qos_violation_ratio=.01*(index+1),
                                  BE_qos_gated_IPC_sum=None if scenario=='qps_only' else 10.*(index+1)),
                     actions=[dict(verified_seconds=190,to_cores=4,to_ways=8),dict(verified_seconds=260,to_cores=5,to_ways=10)],events=[]))
    out=Path(__file__).resolve().parent/'plot_pipeline_fixture'
    render(rows,out,synthetic=True)
    assert all((out/(f'figure{n}.'+ext)).stat().st_size>1000 for n in [13,14,15] for ext in ['pdf','png'])
    print('45 synthetic combinations -> figures13/14/15 PDF+PNG; watermarked,not experiment results')
if __name__=='__main__':main()
