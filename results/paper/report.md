# Автоматический отчёт по экспериментам WSN
## 1. Конфигурация
Baseline: N=100, поле 100×100 м, E0=0.5 J, p=0.05, BS=(50,150), L=4000 bit, max_rounds=5000, Monte-Carlo repetitions=30.
Сравнение является controlled benchmark: топология узлов одинакова для всех трёх алгоритмов внутри каждой replication. K-Means и FCM используют геометрию, а не остаточную энергию. Control/setup overhead отключён и должен быть указан как limitation.
## 2. Baseline: основные численные результаты
| Метрика | LEACH | K-Means | FCM |
|---|---:|---:|---:|
| FND | 556.13 [538.03; 571.94] | 75.30 [73.03; 77.63] | 74.30 [72.43; 76.10] |
| HND | 896.40 [889.27; 903.23] | 1 044.1 [1 036.0; 1 052.4] | 1 064.0 [1 054.3; 1 073.6] |
| LND | 1 298.6 [1 280.3; 1 319.0] | 2 036.7 [2 017.7; 2 056.5] | 2 008.0 [1 991.5; 2 024.0] |
| Jain fairness для выбора CH | 0.8968 [0.8843; 0.9091] | 0.8453 [0.8353; 0.8557] | 0.8531 [0.8426; 0.8634] |
| CV частоты выбора CH | 0.3361 [0.3143; 0.3599] | 0.4268 [0.4103; 0.4431] | 0.4138 [0.3959; 0.4304] |
| Gini частоты выбора CH | 0.1469 [0.1419; 0.1516] | 0.2005 [0.1947; 0.2065] | 0.1958 [0.1900; 0.2014] |
| энергия на доставленный пакет | 5.639e-04 [5.606e-04; 5.672e-04] | 4.895e-04 [4.879e-04; 4.912e-04] | 4.890e-04 [4.874e-04; 4.907e-04] |
| вычислительное время | 0.3558 [0.3422; 0.3689] | 1.2174 [1.1978; 1.2366] | 1.0429 [1.0296; 1.0563] |

## 3. Автоматическая интерпретация baseline
- По метрике **FND** лучший средний результат: **LEACH** = 556.13 (95% CI 538.03–571.94).
- По метрике **HND** лучший средний результат: **FCM** = 1 064.0 (95% CI 1 054.3–1 073.6); изменение относительно LEACH: +18.69%.
- По метрике **LND** лучший средний результат: **K-Means** = 2 036.7 (95% CI 2 017.7–2 056.5); изменение относительно LEACH: +56.84%.
- По метрике **Jain fairness для выбора CH** лучший средний результат: **LEACH** = 0.8968 (95% CI 0.8843–0.9091).
- По метрике **CV частоты выбора CH** лучший средний результат: **LEACH** = 0.3361 (95% CI 0.3143–0.3599).
- По метрике **энергия на доставленный пакет** лучший средний результат: **FCM** = 4.890e-04 (95% CI 4.874e-04–4.907e-04); изменение относительно LEACH: -13.29%.
- По метрике **вычислительное время** лучший средний результат: **LEACH** = 0.3558 (95% CI 0.3422–0.3689).

## 4. Статистическая значимость baseline
- fnd: LEACH vs K-Means, p_Holm=5.19e-06, rank-biserial=1.000, mean paired difference=480.83.
- fnd: LEACH vs FCM, p_Holm=5.19e-06, rank-biserial=1.000, mean paired difference=481.83.
- hnd: LEACH vs K-Means, p_Holm=5.174e-06, rank-biserial=-1.000, mean paired difference=-147.73.
- hnd: LEACH vs FCM, p_Holm=5.174e-06, rank-biserial=-1.000, mean paired difference=-167.57.
- hnd: K-Means vs FCM, p_Holm=0.008459, rank-biserial=-0.551, mean paired difference=-19.83.
- lnd: LEACH vs K-Means, p_Holm=5.197e-06, rank-biserial=-1.000, mean paired difference=-738.10.
- lnd: LEACH vs FCM, p_Holm=5.197e-06, rank-biserial=-1.000, mean paired difference=-709.33.
- lnd: K-Means vs FCM, p_Holm=0.00316, rank-biserial=0.617, mean paired difference=28.77.
- energy_per_delivered_packet_j: LEACH vs K-Means, p_Holm=5.588e-09, rank-biserial=1.000, mean paired difference=7.442e-05.
- energy_per_delivered_packet_j: LEACH vs FCM, p_Holm=5.588e-09, rank-biserial=1.000, mean paired difference=7.492e-05.
- jain_ch_fairness: LEACH vs K-Means, p_Holm=2.766e-05, rank-biserial=0.845, mean paired difference=0.0515.
- jain_ch_fairness: LEACH vs FCM, p_Holm=0.0001257, rank-biserial=0.781, mean paired difference=0.0437.
- ch_cv: LEACH vs K-Means, p_Holm=2.398e-05, rank-biserial=-0.849, mean paired difference=-0.0907.
- ch_cv: LEACH vs FCM, p_Holm=8.815e-05, rank-biserial=-0.794, mean paired difference=-0.0777.
- ch_gini: LEACH vs K-Means, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.0536.
- ch_gini: LEACH vs FCM, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.0489.
- mean_cluster_size_cv: LEACH vs K-Means, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.1409.
- mean_cluster_size_cv: LEACH vs FCM, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.1112.
- mean_cluster_size_cv: K-Means vs FCM, p_Holm=5.588e-09, rank-biserial=0.991, mean paired difference=0.0298.
- mean_intra_cluster_distance_m: LEACH vs K-Means, p_Holm=5.588e-09, rank-biserial=1.000, mean paired difference=21.47.
- mean_intra_cluster_distance_m: LEACH vs FCM, p_Holm=5.588e-09, rank-biserial=1.000, mean paired difference=20.74.
- mean_intra_cluster_distance_m: K-Means vs FCM, p_Holm=2.08e-05, rank-biserial=-0.819, mean paired difference=-0.7262.
- runtime_s: LEACH vs K-Means, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.8616.
- runtime_s: LEACH vs FCM, p_Holm=5.588e-09, rank-biserial=-1.000, mean paired difference=-0.6871.
- runtime_s: K-Means vs FCM, p_Holm=5.588e-09, rank-biserial=1.000, mean paired difference=0.1745.

## 5. Sensitivity analysis
### S1
- N=100: максимальный средний HND у **FCM** (1 053.4, 95% CI 1 041.8–1 064.5).
- N=200: максимальный средний HND у **FCM** (1 079.9, 95% CI 1 071.8–1 086.9).
- N=50: максимальный средний HND у **FCM** (1 034.3, 95% CI 1 022.5–1 045.9).
- N=500: максимальный средний HND у **K-Means** (1 101.0, 95% CI 1 097.1–1 104.8).
### S2
- 100x100 m: максимальный средний HND у **K-Means** (1 052.3, 95% CI 1 042.2–1 062.2).
- 200x200 m: максимальный средний HND у **FCM** (365.53, 95% CI 356.43–374.90).
- 300x300 m: максимальный средний HND у **FCM** (109.87, 95% CI 106.53–113.07).
- 50x50 m: максимальный средний HND у **FCM** (1 222.2, 95% CI 1 210.4–1 234.5).
### S3
- p=0.03: максимальный средний HND у **FCM** (1 064.2, 95% CI 1 056.2–1 071.9).
- p=0.05: максимальный средний HND у **K-Means** (1 053.9, 95% CI 1 043.6–1 064.0).
- p=0.07: максимальный средний HND у **K-Means** (1 021.4, 95% CI 1 010.2–1 033.0).
- p=0.10: максимальный средний HND у **K-Means** (976.63, 95% CI 967.83–986.00).
### S4
- center: максимальный средний HND у **FCM** (1 218.2, 95% CI 1 206.2–1 231.1).
- edge: максимальный средний HND у **K-Means** (1 178.8, 95% CI 1 170.2–1 187.6).
- outside: максимальный средний HND у **K-Means** (1 053.2, 95% CI 1 047.0–1 059.4).
### S5
- E0=0.25 J: максимальный средний HND у **FCM** (527.27, 95% CI 521.53–533.10).
- E0=0.5 J: максимальный средний HND у **FCM** (1 059.3, 95% CI 1 049.1–1 070.7).
- E0=1 J: максимальный средний HND у **FCM** (2 098.0, 95% CI 2 073.9–2 120.5).
### S6
- N=100; side=100.0m: максимальный средний HND у **K-Means** (1 050.3, 95% CI 1 039.5–1 060.8).
- N=200; side=141.4m: максимальный средний HND у **FCM** (772.27, 95% CI 763.90–781.67).
- N=400; side=200.0m: максимальный средний HND у **K-Means** (391.50, 95% CI 386.13–397.23).
- N=50; side=70.7m: максимальный средний HND у **FCM** (1 127.7, 95% CI 1 114.0–1 140.4).

## 6. Контроль качества и ограничения
- Censored runs: FND=0, HND=0, LND=0. Если censoring заметный, увеличьте `--max-rounds`; иначе LND нельзя честно сравнивать как наблюдённую величину.
- Низкая fairness K-Means/FCM в данном baseline может быть закономерной: при статической геометрии один и тот же узел остаётся ближайшим к центроиду. Для Q1/Q2 это естественная точка перехода к собственному Energy-Aware варианту с residual-energy term и/или ротацией CH.
- `total_energy_consumed_j` нельзя интерпретировать отдельно от lifetime: алгоритм, который раньше уничтожил сеть, может формально потребить меньше энергии к моменту остановки. Для сравнения эффективности используйте также `energy_per_delivered_packet_j` и residual-energy curves.
- Для финальной рукописи рекомендуется 30–100 paired Monte-Carlo repetitions и reporting: mean±SD, median[IQR], bootstrap 95% CI, Friedman, pairwise Wilcoxon-Holm и effect size.
