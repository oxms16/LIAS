# Fresh tests of adapted RF models

The experiment finished on 2026-11-28 at 18:59:44 Beijing time with exit code 0: 12/12 technical and 36/36 evaluation runs, without retries. Evaluation contains 16,992,008 measurement requests, 12 physical runs per application and 90 scored inputs per class, totaling 1080 fresh inputs. Models were frozen before testing; training, development, technical and evaluation runs use separate seeds.

## Original and adapted RF on the same fresh inputs

| Application | Original RF correct/total | Adapted RF correct/total | Original accuracy | Adapted accuracy | Change (pp) | Adapted macro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Masstree | 185/360 | 356/360 | 51.39% | 98.89% | +47.50 | 0.9889 |
| Specjbb | 155/360 | 338/360 | 43.06% | 93.89% | +50.83 | 0.9380 |
| Login | 182/360 | 298/360 | 50.56% | 82.78% | +32.22 | 0.8260 |

The original RF is also scored on these fresh inputs, so its scores differ from the Nov 24 D36 results. Paired comparisons use the table above. Earlier local scores of 100%/92.50%/87.22% were development replay scores; 98.89%/93.89%/82.78% are the adapted-model results on fresh evaluation runs.

Each application uses 120 training inputs from four technical runs with seed 7151, an RF with 100 trees and seed 42, and the original ten raw 1 s counters. Server sklearn 1.3-compatible weights were fitted once before fresh tests and match local 1.8 predictions on development data. Technical seed 7451 and evaluation seeds 7401/7403/7405 retain stress, resource, QPS, scoring-window and validity settings. Both RFs use identical inputs without relabeling, sample selection or accuracy-based retries.

## Per-class recall

| Application | Normal (original to adapted) | CPU | Cache | Memory |
| --- | ---: | ---: | ---: | ---: |
| Masstree | 100.00%→100.00% | 0.00%→100.00% | 5.56%→95.56% | 100.00%→100.00% |
| Specjbb | 98.89%→97.78% | 0.00%→100.00% | 72.22%→77.78% | 1.11%→100.00% |
| Login | 100.00%→75.56% | 100.00%→100.00% | 2.22%→55.56% | 0.00%→100.00% |

The adapted RF correctly classifies all 90 CPU and 90 memory inputs for each application. Of 88 remaining errors, 87 confuse normal and cache conditions; the other is Specjbb cache classified as memory. Login misclassifies 22/90 normal inputs as cache and 40/90 cache inputs as normal: normal recall changes from 100% to 75.56%, and cache recall from 2.22% to 55.56%. Aggregate improvements do not imply improvement in every class.

Results vary by run: seed 7405 gives Login normal 14/30 and cache 0/30, and Specjbb cache 12/30. All run and seed results are retained. The by-seed CSV pools 120 inputs across four classes per seed. Sample SD describes variation across three seeds; 360 correlated frames are not independent experimental repetitions.

## Existing independent results for six applications with different evaluation sizes

| Application | Inputs | Accuracy | Result identity |
| --- | ---: | ---: | --- |
| Xapian | 2813 | 88.59% | Existing independent validation, Nov 22 |
| Moses | 320 | 97.81% | Existing independent validation, Nov 22 |
| Img-dnn | 172 | 99.42% | Existing independent validation, Nov 22 |
| Masstree | 360 | 98.89% | Fresh D36 with adapted RF |
| Specjbb | 360 | 93.89% | Fresh D36 with adapted RF |
| Login | 360 | 82.78% | Fresh D36 with adapted RF |

Existing Xapian results span multiple resource/request configurations; Moses and Img-dnn retain their independent runs. The other three applications use four conditions and three seeds under the original model configurations. These are not one common six-application matrix, and no pooled six-application accuracy is calculated.

## Audit and data

Raw perf, request-latency and fixed-window audits passed for 48 runs; original audit/D_result files are retained. Adapted RF predictions/probabilities on 1440 technical/evaluation inputs and original RF outputs on 1080 fresh evaluation inputs match the original sklearn environment. Local array inference and run/application statistics agree. Files, CPU/NUMA/memory/quota and CAT were restored, PMU multiplexing returned to 4 ms, and source/model identities were preserved.

All 2205 transferred files (894,907,714 uncompressed bytes) passed SHA verification. The 392,513,605-byte archive has SHA256 4fe61873cf0beff92999a21746f669112e6c96e2fe07a8b3e0c0cd9f3cca36d3. completed_raw_20261128 retains request latencies, raw perf, stress witnesses, configurations, source identities, training provenance and all model versions.

Tables: fresh_D36_comparison.csv, fresh_D36_by_run.csv, fresh_D36_by_seed.csv, fresh_D36_per_class.csv, fresh_D36_predictions_1080.csv and six_LC_D_versioned_summary.csv. Machine-readable summary: fresh_D36_processed_results.json. Verification: completion_verification.json, full_raw_local_transfer_verification.json and local_metric_verification.json.

## Versions and follow-up

This completes independent validation of adapted D weights. Existing models and D/F/real-BE results retain their identities. Integrating adapted weights into online monitoring requires checking the corresponding three applications in F. No new F or further tuning was started. Remaining work concerns normal/cache separation using independent training and fresh testing, rather than tuning on these evaluation inputs. Manuscript and figures were unchanged.
