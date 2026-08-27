# Сравнение кластеризации в WSN

[![CI](https://github.com/kaifuzn/WSN-Clustering-Comparison/actions/workflows/ci.yml/badge.svg)](https://github.com/kaifuzn/WSN-Clustering-Comparison/actions/workflows/ci.yml)

[English](README.md) · [Рукопись](paper/manuscript.docx) · [Полные результаты](results/paper/report.md)

Репозиторий сопровождает статью **«Сравнительный анализ K-Means, Fuzzy C-Means и LEACH для энергоэффективного выбора кластерных голов в беспроводных сенсорных сетях»**. В единой first-order radio model контролируемо сравниваются три механизма выбора cluster head:

- вероятностный LEACH с временной ротацией CH;
- geometry-only K-Means с выбором ближайшего к центроиду физического узла;
- geometry-only Fuzzy C-Means (FCM) с переводом нечётких memberships в жёсткие кластеры и выбором ближайшего к центру физического узла.

Опубликованный эксперимент включает 23 базовые и sensitivity-конфигурации, 30 парных повторов Монте-Карло для каждой конфигурации и 2070 запусков алгоритмов. Внутри каждого парного повтора алгоритмы получают одну топологию, а все seeds вычисляются детерминированно.

![Сравнение времени жизни в baseline](results/paper/figures/fig_lifetime_metrics.png)

## Основные результаты baseline

| Алгоритм | FND, раундов | HND, раундов | LND, раундов | Энергия / доставленный пакет, J | Jain fairness CH |
|---|---:|---:|---:|---:|---:|
| LEACH | **556,1** | 896,4 | 1 298,6 | 5,639×10⁻⁴ | **0,897** |
| K-Means | 75,3 | 1 044,1 | **2 036,7** | 4,895×10⁻⁴ | 0,845 |
| FCM | 74,3 | **1 064,0** | 2 008,0 | **4,890×10⁻⁴** | 0,853 |

LEACH лучше всего откладывает первую смерть узла и равномернее распределяет роль CH. FCM даёт максимальный HND и минимальную среднюю энергию на доставленный пакет. K-Means даёт максимальный LND. Bootstrap confidence intervals, критерии Friedman, парные Wilcoxon-тесты с коррекцией Holm и rank-biserial effect sizes приведены в [автоматическом отчёте](results/paper/report.md) и [таблице статистики](results/paper/statistics.csv).

## Воспроизведение

Рекомендуется Python 3.10 или новее; опубликованные артефакты получены на Python 3.12.10.

```bash
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

Сначала выполните быструю проверку:

```bash
python -m unittest discover -s tests -v
python wsn_full_experiments.py \
  --preset smoke \
  --scenarios S0 \
  --replications 1 \
  --max-rounds 50 \
  --no-pdf \
  --output results/generated/smoke
```

Полное воспроизведение всех сценариев статьи — 30 парных повторов и до 5000 раундов:

```bash
python wsn_full_experiments.py \
  --preset paper \
  --jobs 4 \
  --output results/reproduced
```

В Windows PowerShell команду можно ввести одной строкой либо заменить завершающие `\` на обратные апострофы. Параллельный порядок завершения задач не влияет на отсортированные CSV и детерминированные seeds; время исполнения зависит от компьютера и текущей нагрузки.

Пересборка DOCX из опубликованных результатов и рисунков:

```bash
python scripts/build_manuscript.py
```

## Дизайн эксперимента

Baseline: 100 узлов в поле 100×100 м, начальная энергия 0,5 J, целевая доля CH 0,05, BS в точке (50, 150) м, пакет 4000 бит, seed `20260825`, максимум 5000 раундов.

| Сценарий | Фактор | Уровни |
|---|---|---|
| S0 | Baseline | Одна опорная конфигурация |
| S1 | Число узлов при фиксированной площади | 50, 100, 200, 500 |
| S2 | Сторона квадратного поля | 50, 100, 200, 300 м |
| S3 | Целевая доля CH | 0,03; 0,05; 0,07; 0,10 |
| S4 | Положение BS | центр, граница, снаружи |
| S5 | Начальная энергия узла | 0,25; 0,5; 1,0 J |
| S6 | Масштабирование с постоянной плотностью | 50, 100, 200, 400 узлов |

Метрики: FND/HND/LND, остаточная и затраченная энергия, доставленные пакеты, энергия на доставленный пакет, равномерность назначения CH (Jain, CV, Gini), CV размеров кластеров, расстояние member-to-CH и полное wall-clock время запуска.

## Структура

```text
.
├── wsn_full_experiments.py     # симуляция, статистика, графики и отчёт
├── requirements.txt            # совместимые диапазоны зависимостей
├── requirements-lock.txt       # версии опубликованного эксперимента
├── tests/                       # быстрые детерминированные проверки
├── scripts/build_manuscript.py # пересборка DOCX
├── paper/                       # рукопись и редактируемый каркас
└── results/paper/               # данные, статистика, рисунки и seeds
```

Главные файлы результатов:

- `config.json` — полная конфигурация симуляции и radio model;
- `seeds.csv` — парные topology seeds и algorithm seeds;
- `run_metrics.csv` — lifetime, energy, fairness и runtime каждого запуска;
- `round_metrics.csv.gz` — baseline-кривые выживания и энергии по раундам;
- `summary.csv` — mean, SD, median, IQR и bootstrap 95% CI;
- `statistics.csv` — Friedman, парные Wilcoxon-Holm и effect sizes;
- `figures/` — рисунки статьи в PNG и PDF;
- `samples/` — baseline-снимки кластеризации в формате NumPy.

## Границы применимости

- K-Means и FCM намеренно не используют остаточную энергию. Повторный выбор узлов около центроидов — ожидаемое свойство этих baseline, а не ошибка реализации.
- Не моделируются служебный обмен, коллизии, повторные передачи и MAC contention. Это controlled data-plane benchmark, благоприятный для централизованных K-Means/FCM.
- Runtime — полное wall-clock время алгоритмического запуска, а не изолированный benchmark ядра кластеризации.
- Результат — фазовый trade-off, а не универсальный победитель. Небольшие различия K-Means и FCM нельзя переносить за пределы исследованных конфигураций.

## Цитирование и лицензия

В рукописи пока не заполнены авторы, аффилиации, ORCID, журнал и DOI. До финализации метаданных указывайте название статьи, URL репозитория и точный commit.

Лицензия на код и данные пока не выбрана. Публичность репозитория сама по себе не даёт прав на повторное использование; перед приглашением внешних участников следует добавить явную лицензию.
