#!/usr/bin/env python3
"""Populate the WSN manuscript skeleton from the completed experiment outputs."""

from __future__ import annotations

import copy
import math
import platform
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy
import sklearn
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from docx.table import Table
from docx.text.paragraph import Paragraph


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "paper" / "manuscript_skeleton.docx"
RESULTS = ROOT / "results" / "paper"
FIGURES = RESULTS / "figures"
OUTPUT = ROOT / "paper" / "manuscript.docx"
ALGORITHMS = ("LEACH", "K-Means", "FCM")


def bootstrap_mean_ci(values: np.ndarray, seed: int = 20260825, n: int = 2000) -> tuple[float, float]:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(values), size=(n, len(values)))
    means = values[idx].mean(axis=1)
    lo, hi = np.quantile(means, [0.025, 0.975])
    return float(lo), float(hi)


def fmt_round(value: float) -> str:
    return f"{value:,.1f}".replace(",", " ")


def fmt_p(value: float) -> str:
    if not np.isfinite(value):
        return "n/a"
    if value < 0.001:
        return f"{value:.2e}"
    return f"{value:.4f}"


def fmt_mean_ci(row: pd.Series, digits: int = 1, scientific: bool = False) -> str:
    if scientific:
        return f"{row['mean']:.3e} ({row['ci95_low']:.3e}-{row['ci95_high']:.3e})"
    if digits == 0:
        return f"{row['mean']:.0f} ({row['ci95_low']:.0f}-{row['ci95_high']:.0f})"
    return f"{row['mean']:.{digits}f} ({row['ci95_low']:.{digits}f}-{row['ci95_high']:.{digits}f})"


def set_run_font(run, name: str = "Times New Roman", size: float | None = None) -> None:
    run.font.name = name
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:ascii"), name)
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:hAnsi"), name)
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)


def set_paragraph_text(paragraph: Paragraph, text: str, preserve_run_format: bool = False) -> None:
    saved_rpr = None
    if preserve_run_format and paragraph.runs and paragraph.runs[0]._element.rPr is not None:
        saved_rpr = copy.deepcopy(paragraph.runs[0]._element.rPr)
    paragraph._p.clear_content()
    run = paragraph.add_run(text)
    if saved_rpr is not None:
        run._r.remove(run._r.rPr) if run._r.rPr is not None else None
        run._r.insert(0, saved_rpr)


def delete_paragraph(paragraph: Paragraph) -> None:
    element = paragraph._element
    element.getparent().remove(element)
    paragraph._p = paragraph._element = None


def find_paragraph(doc: Document, startswith: str) -> Paragraph:
    matches = [p for p in doc.paragraphs if p.text.startswith(startswith)]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one paragraph starting with {startswith!r}, found {len(matches)}")
    return matches[0]


def insert_paragraph_after(paragraph: Paragraph, text: str = "", style: str = "Normal") -> Paragraph:
    new_p = OxmlElement("w:p")
    paragraph._p.addnext(new_p)
    result = Paragraph(new_p, paragraph._parent)
    result.style = style
    if text:
        result.add_run(text)
    return result


def insert_paragraph_after_table(table: Table, text: str = "", style: str = "Normal") -> Paragraph:
    new_p = OxmlElement("w:p")
    table._tbl.addnext(new_p)
    result = Paragraph(new_p, table._parent)
    result.style = style
    if text:
        result.add_run(text)
    return result


def set_cell_text(cell, text: str, *, bold: bool = False, align=WD_ALIGN_PARAGRAPH.CENTER) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run(text)
    set_run_font(run, size=8.0)
    run.bold = bold
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def set_table_row(table: Table, row_index: int, values: list[str]) -> None:
    for col, value in enumerate(values):
        set_cell_text(
            table.cell(row_index, col),
            value,
            bold=(row_index == 0),
            align=WD_ALIGN_PARAGRAPH.LEFT if col == 0 else WD_ALIGN_PARAGRAPH.CENTER,
        )


def remove_table_borders(table: Table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = qn(f"w:{edge}")
        node = borders.find(tag)
        if node is None:
            node = OxmlElement(f"w:{edge}")
            borders.append(node)
        node.set(qn("w:val"), "nil")


def add_picture(paragraph: Paragraph, path: Path, alt_text: str, width_inches: float = 6.1) -> None:
    paragraph._p.clear_content()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(3)
    paragraph.paragraph_format.space_after = Pt(3)
    shape = paragraph.add_run().add_picture(str(path), width=Inches(width_inches))
    shape._inline.docPr.set("descr", alt_text)


def put_picture_in_placeholder(table: Table, path: Path, alt_text: str) -> None:
    remove_table_borders(table)
    cell = table.cell(0, 0)
    cell.text = ""
    add_picture(cell.paragraphs[0], path, alt_text)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def make_additional_figures(run_df: pd.DataFrame, round_df: pd.DataFrame, ch_df: pd.DataFrame) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    colors = ["#4C78A8", "#F58518", "#54A24B"]

    base_ch = ch_df[(ch_df["scenario"] == "S0") & (ch_df["level"] == "baseline")].copy()
    normalized: list[np.ndarray] = []
    for alg in ALGORITHMS:
        g = base_ch[base_ch["algorithm"] == alg].copy()
        g["normalized_count"] = g.groupby("replication")["ch_count"].transform(
            lambda x: x / max(float(x.mean()), 1e-12)
        )
        normalized.append(g["normalized_count"].to_numpy())
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    box = ax.boxplot(normalized, tick_labels=ALGORITHMS, showfliers=False, patch_artist=True)
    for patch, color in zip(box["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.65)
    ax.axhline(1.0, color="#444444", linewidth=1, linestyle="--")
    ax.set_ylabel("Normalized CH selections per node")
    ax.set_title("Distribution of cluster-head assignment load")
    ax.grid(True, axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(FIGURES / "fig_ch_assignment_distribution.png", dpi=300, bbox_inches="tight")
    fig.savefig(FIGURES / "fig_ch_assignment_distribution.pdf", bbox_inches="tight")
    plt.close(fig)

    base_runs = run_df[(run_df["scenario"] == "S0") & (run_df["level"] == "baseline")]
    base_rounds = round_df[(round_df["scenario"] == "S0") & (round_df["level"] == "baseline")].copy()
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for alg, color in zip(ALGORITHMS, colors):
        hnd = base_runs[base_runs["algorithm"] == alg].set_index("replication")["hnd"]
        min_hnd = int(hnd.min())
        g = base_rounds[
            (base_rounds["algorithm"] == alg)
            & (base_rounds["round"] >= 1)
            & (base_rounds["round"] <= min_hnd)
        ]
        by_round = g.groupby("round")["cluster_size_cv_round"]
        mean = by_round.mean()
        sem = by_round.std().fillna(0) / np.sqrt(by_round.count().clip(lower=1))
        ax.plot(mean.index, mean.values, label=alg, color=color)
        ax.fill_between(mean.index, mean - 1.96 * sem, mean + 1.96 * sem, color=color, alpha=0.14)
    ax.set_xlabel("Round")
    ax.set_ylabel("Cluster-size CV")
    ax.set_title("Cluster-size balance before HND")
    ax.grid(True, alpha=0.25)
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIGURES / "fig_cluster_size_cv_to_hnd.png", dpi=300, bbox_inches="tight")
    fig.savefig(FIGURES / "fig_cluster_size_cv_to_hnd.pdf", bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    summary = pd.read_csv(RESULTS / "summary.csv")
    stats = pd.read_csv(RESULTS / "statistics.csv")
    run_df = pd.read_csv(RESULTS / "run_metrics.csv")
    round_df = pd.read_csv(RESULTS / "round_metrics.csv.gz")
    ch_df = pd.read_csv(RESULTS / "ch_counts.csv.gz")
    make_additional_figures(run_df, round_df, ch_df)

    doc = Document(SOURCE)
    tables = doc.tables

    def sr(metric: str, alg: str, scenario: str = "S0", level: str = "baseline") -> pd.Series:
        q = summary[
            (summary["scenario"] == scenario)
            & (summary["level"] == level)
            & (summary["algorithm"] == alg)
            & (summary["metric"] == metric)
        ]
        if len(q) != 1:
            raise RuntimeError(f"Missing summary row: {scenario}/{level}/{alg}/{metric}")
        return q.iloc[0]

    def stat_row(metric: str, a: str | None = None, b: str | None = None) -> pd.Series:
        q = stats[
            (stats["scenario"] == "S0")
            & (stats["level"] == "baseline")
            & (stats["metric"] == metric)
        ]
        if a is None:
            q = q[q["test"] == "Friedman"]
        else:
            q = q[(q["algorithm_a"] == a) & (q["algorithm_b"] == b)]
        if len(q) != 1:
            raise RuntimeError(f"Missing statistics row: {metric}/{a}/{b}")
        return q.iloc[0]

    base_means = {
        alg: {metric: float(sr(metric, alg)["mean"]) for metric in (
            "fnd", "hnd", "lnd", "energy_per_delivered_packet_j",
            "jain_ch_fairness", "ch_cv", "mean_cluster_size_cv",
            "mean_intra_cluster_distance_m", "runtime_s"
        )}
        for alg in ALGORITHMS
    }
    lnd_km_gain = 100 * (base_means["K-Means"]["lnd"] / base_means["LEACH"]["lnd"] - 1)
    hnd_fcm_gain = 100 * (base_means["FCM"]["hnd"] / base_means["LEACH"]["hnd"] - 1)
    epp_fcm_reduction = 100 * (1 - base_means["FCM"]["energy_per_delivered_packet_j"] / base_means["LEACH"]["energy_per_delivered_packet_j"])
    intra_km_reduction = 100 * (1 - base_means["K-Means"]["mean_intra_cluster_distance_m"] / base_means["LEACH"]["mean_intra_cluster_distance_m"])

    abstract_en = (
        "Energy limitation remains one of the principal constraints on the lifetime of wireless sensor networks (WSNs), "
        "because cluster heads perform additional reception, aggregation, and long-range transmission operations. This study "
        "reports a controlled benchmark of probabilistic LEACH, centroid-based K-Means, and Fuzzy C-Means (FCM) under an "
        "identical first-order radio model, paired network topologies, and 30 Monte-Carlo replications for each of 23 baseline "
        "and sensitivity configurations. In the baseline scenario, LEACH provided the longest stability period (FND "
        f"{fmt_round(base_means['LEACH']['fnd'])} rounds), whereas FCM achieved the largest HND "
        f"({fmt_round(base_means['FCM']['hnd'])} rounds; +{hnd_fcm_gain:.1f}% versus LEACH) and K-Means the largest LND "
        f"({fmt_round(base_means['K-Means']['lnd'])} rounds; +{lnd_km_gain:.1f}%). FCM reduced energy per delivered packet by "
        f"{epp_fcm_reduction:.1f}% relative to LEACH, while LEACH retained the highest temporal cluster-head fairness "
        f"(Jain index {base_means['LEACH']['jain_ch_fairness']:.3f}). Paired Friedman and Wilcoxon-Holm tests confirmed the "
        "main lifetime, efficiency, and fairness contrasts. The results reveal a reproducible trade-off: LEACH protects against "
        "early node death, while geometry-based methods improve later-life operation and useful energy efficiency at the cost "
        "of repeatedly loading centroid-near nodes."
    )
    abstract_ru = (
        "Ограниченный запас энергии сенсорных узлов является одним из ключевых факторов, определяющих срок службы "
        "беспроводной сенсорной сети (WSN). В работе выполнено контролируемое сравнение вероятностного протокола LEACH, "
        "геометрической кластеризации K-Means и нечёткой кластеризации Fuzzy C-Means (FCM) при единой first-order radio "
        "model, парных топологиях и 30 повторах Монте-Карло для каждой из 23 базовых и sensitivity-конфигураций. В baseline "
        f"LEACH обеспечил наиболее длительный stability period (FND {fmt_round(base_means['LEACH']['fnd'])} раунда), FCM - "
        f"максимальный HND ({fmt_round(base_means['FCM']['hnd'])} раунда; +{hnd_fcm_gain:.1f}% к LEACH), а K-Means - "
        f"максимальный LND ({fmt_round(base_means['K-Means']['lnd'])} раунда; +{lnd_km_gain:.1f}%). FCM снизил энергию на "
        f"доставленный пакет на {epp_fcm_reduction:.1f}% относительно LEACH, тогда как LEACH показал наибольшую временную "
        f"равномерность назначения кластерных голов (Jain index {base_means['LEACH']['jain_ch_fairness']:.3f}). Парные "
        "критерии Friedman и Wilcoxon с коррекцией Holm подтвердили основные различия по времени жизни, эффективности и "
        "fairness. Получен воспроизводимый компромисс: LEACH откладывает первую смерть узла, а геометрические методы "
        "продлевают поздние стадии жизни сети и повышают полезную энергоэффективность ценой повторной нагрузки на узлы, "
        "близкие к центроидам."
    )
    set_paragraph_text(find_paragraph(doc, "Energy limitation remains"), abstract_en)
    set_paragraph_text(find_paragraph(doc, "Ограниченный запас энергии"), abstract_ru)
    delete_paragraph(find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] В финальной версии Abstract"))
    delete_paragraph(find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] После получения данных заменить последнее"))

    hypothesis_text = (
        f"Проверка гипотез по данным baseline показала следующее. H1 подтверждена: K-Means сократил среднее расстояние "
        f"member-to-CH на {intra_km_reduction:.1f}% относительно LEACH, но снизил JFI_CH с "
        f"{base_means['LEACH']['jain_ch_fairness']:.3f} до {base_means['K-Means']['jain_ch_fairness']:.3f}. H2 подтверждена "
        "частично: FCM и K-Means близки по энергии на доставленный пакет, однако FCM улучшил HND и уступил по LND; ожидаемый "
        "больший wall-clock overhead FCM в данной векторизованной реализации с кэшированием не наблюдался. H3 подтверждена "
        "для temporal fairness и stability period LEACH. H4 не получила монотонного подтверждения: преимущество "
        "геометрических методов возрастало до области 200×200 м, но уменьшалось при 300×300 м и при внешней BS."
    )
    set_paragraph_text(find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Гипотезы сформулированы"), hypothesis_text)
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Для сильной Q1–Q2 подачи"),
        "Полученный benchmark показывает направление дальнейшего усиления работы: добавить отдельный Energy-Aware K-Means/FCM с residual-energy term и ротацией CH, сохранив LEACH, K-Means и FCM неизменными baselines."
    )

    fcm_method = (
        "В эксперименте использовались m=2.0, tolerance=1e-5 и max_iter=150; membership matrix инициализировалась "
        "псевдослучайно от фиксированного алгоритм-специфичного seed. Реализация выполнена на NumPy, а нормировка "
        "memberships контролировалась непосредственно формулой обновления."
    )
    set_paragraph_text(find_paragraph(doc, "Рекомендуемый baseline: m=2.0"), fcm_method)
    set_paragraph_text(
        find_paragraph(doc, "В scikit-learn рекомендуется использовать KMeans"),
        "В реализации использован scikit-learn KMeans(n_clusters=k_alive, init=\"k-means++\", n_init=10, random_state=seed). "
        "Если число живых узлов становилось меньше k, применялось k_alive=min(k,N_alive)."
    )
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Критически важно не выбирать"),
        "В выполненном benchmark K-Means и FCM не используют residual energy при выборе CH: физическая голова определяется только геометрической близостью к соответствующему центроиду."
    )

    env_text = (
        f"Эксперименты выполнены в {platform.platform()}, Python {platform.python_version()}, NumPy {np.__version__}, "
        f"pandas {pd.__version__}, scikit-learn {sklearn.__version__}, SciPy {scipy.__version__} и Matplotlib "
        f"{plt.matplotlib.__version__}. NumPy использовался для векторных операций, energy bookkeeping и FCM; "
        "scikit-learn - для K-Means; pandas - для агрегации; SciPy - для статистических тестов; Matplotlib - для графиков."
    )
    set_paragraph_text(find_paragraph(doc, "Симулятор предлагается реализовать на Python"), env_text)
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] В финальной Methods указать"),
        "Полный воспроизводимый запуск: python wsn_full_experiments.py --preset paper --output results/reproduced --jobs 10. Базовый seed равен 20260825; конфигурация сохранена в config.json."
    )
    set_paragraph_text(
        find_paragraph(doc, "Для K-Means вычислительная сложность одного fit"),
        "Для K-Means вычислительная сложность одного fit оценивается как O(NkI), где I - число итераций; FCM имеет тот же порядок, "
        "но хранит и обновляет полную membership matrix. LEACH выполняет локальный вероятностный выбор и поиск ближайшего CH с порядком O(Nk). "
        "В реализованном pipeline регистрировалось end-to-end wall-clock время всего algorithm run, включая clustering и одинаковое для методов "
        "обновление коммуникации; изолированное время clustering kernel и CPU time не измерялись."
    )
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Нужно заранее решить семантику"),
        "Смерть внутри раунда обрабатывалась одинаково для всех методов: узел, которому недостаточно энергии для своей передачи, расходовал остаток энергии и его пакет не доставлялся; если CH не мог оплатить приём, агрегацию и передачу в BS, кластер не доставлял данные в этом раунде."
    )
    set_paragraph_text(
        find_paragraph(doc, "Для каждого сочетания параметров рекомендуется не менее 30"),
        "Для каждого из 23 сочетаний параметров использованы 30 независимых топологий. Внутри каждой replication все три алгоритма получали одну и ту же топологию, что формировало paired design и уменьшало дисперсию сравнений."
    )
    set_paragraph_text(
        find_paragraph(doc, "Пример схемы: topology_seed=s"),
        "Topology seed и алгоритм-специфичные seeds детерминированно вычислялись SHA-256-хешированием base seed, scenario, level, replication и имени алгоритма; полный список сохранён в results/paper/seeds.csv."
    )
    set_paragraph_text(
        find_paragraph(doc, "Измеряется время clustering/CH selection на раунд"),
        "Для каждого запуска измерялось end-to-end wall-clock время от инициализации алгоритма до завершения round loop; для сопоставления оно дополнительно нормировалось на число выполненных раундов. "
        "Метрика включает clustering/CH selection и общую коммуникационную модель, поэтому не является изолированным временем ядра кластеризации. Для FCM сохранялось суммарное число итераций, "
        "а число внутренних итераций K-Means не логировалось. Энергопотребление вычислителя не включалось, поскольку K-Means/FCM предполагались централизованными на BS."
    )
    set_paragraph_text(
        find_paragraph(doc, "Основные сравнения выполняются на run-level metrics"),
        "Основные сравнения выполнялись на run-level metrics: FND, HND, LND, energy per delivered packet, JFI_CH, CV/Gini частоты выбора CH, "
        "mean cluster-size CV, mean intra-cluster distance и wall-clock runtime. Для каждой метрики применялся Friedman test для трёх связанных алгоритмов; "
        "затем выполнялись парные Wilcoxon signed-rank tests для LEACH-K-Means, LEACH-FCM и K-Means-FCM с коррекцией Holm."
    )
    set_paragraph_text(
        find_paragraph(doc, "Помимо статистической значимости необходимо сообщать effect size"),
        "Для парных сравнений сообщались rank-biserial correlation, средняя парная разность и её bootstrap 95% confidence interval. "
        "Описательная статистика включает mean, SD, median, IQR и bootstrap 95% CI среднего; число bootstrap resamples равно 2000."
    )
    delete_paragraph(find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Не выбирать тест постфактум"))

    set_paragraph_text(
        find_paragraph(doc, "FND характеризует stability period"),
        "FND характеризует stability period, HND - центральную фазу деградации, LND - полную продолжительность работы. "
        "AUC кривой Alive Nodes versus Rounds в основной анализ не включалась."
    )

    # Confirm the parameter table reflects the executed configuration.
    set_cell_text(tables[2].cell(0, 1), "Значение в эксперименте", bold=True)
    set_cell_text(tables[2].cell(13, 1), "5000 (все запуски достигли LND)")
    set_cell_text(tables[2].cell(9, 2), "Параметр задан; control overhead отключён")
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Параметры Table 3"),
        "Параметры Table 3 соответствуют выполненному baseline; значения радиомодели и размера пакета следует дополнительно сверить с требованиями целевого журнала и обоснованием из литературы."
    )
    set_paragraph_text(find_paragraph(doc, "Table 3. Предварительные параметры"), "Table 3. Параметры выполненного baseline-эксперимента.", True)
    set_paragraph_text(find_paragraph(doc, "Table 5. Рекомендуемая архитектура"), "Table 5. Архитектура программной реализации.", True)
    set_cell_text(tables[5].cell(7, 2), "N=50/100/200/400; side=70.7/100/141.4/200 m")
    set_cell_text(tables[2].cell(10, 2), "Целевая доля; k=5 при N=100")
    set_paragraph_text(find_paragraph(doc, "Table 7. План статистического анализа"), "Table 7. Применённый статистический анализ.", True)
    set_cell_text(tables[6].cell(0, 1), "Применённый метод", bold=True)

    set_paragraph_text(find_paragraph(doc, "Предполагаемый вклад работы"), "Вклад работы состоит в следующем:")
    set_paragraph_text(
        find_paragraph(doc, "Обзоры 2024 года показывают переход"),
        "Обзоры 2024 года показывают переход от классических probabilistic protocols к комбинированным, fuzzy-, optimization- и machine-learning-based подходам [6, 7]. "
        "В dense WSN уже применяются graph neural networks, где кластеризация сочетается с отдельной схемой выбора CH и маршрутизацией [8]. "
        "На этом фоне настоящая работа позиционируется как прозрачный controlled benchmark трёх базовых механизмов, который выявляет условия их преимущества и создаёт основание для последующей energy-aware модификации."
    )

    results_intro = (
        "Всего выполнено 2070 algorithm runs: 23 конфигурации × 30 парных топологий × 3 алгоритма. Ни один запуск "
        "не был цензурирован по FND, HND или LND при ограничении 5000 раундов. Далее приведены средние значения, "
        "bootstrap 95% CI и результаты парных непараметрических тестов."
    )
    set_paragraph_text(find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Раздел Results"), results_intro)

    baseline_text = (
        f"Кривые выживания показывают принципиально разные профили деградации. LEACH отложил FND до "
        f"{fmt_round(base_means['LEACH']['fnd'])} раунда (95% CI {fmt_round(sr('fnd','LEACH')['ci95_low'])}-"
        f"{fmt_round(sr('fnd','LEACH')['ci95_high'])}), тогда как K-Means и FCM потеряли первый узел уже на "
        f"{fmt_round(base_means['K-Means']['fnd'])} и {fmt_round(base_means['FCM']['fnd'])} раундах. После этой ранней "
        f"потери геометрические методы дольше сохраняли оставшуюся сеть: FCM достиг максимального HND "
        f"{fmt_round(base_means['FCM']['hnd'])}, а K-Means - максимального LND {fmt_round(base_means['K-Means']['lnd'])} раунда."
    )
    set_paragraph_text(find_paragraph(doc, "В данном подразделе следует сначала представить"), baseline_text)
    put_picture_in_placeholder(tables[7], FIGURES / "fig_alive_nodes.png", "Alive nodes versus round in the baseline scenario")
    set_paragraph_text(find_paragraph(doc, "Figure 1."), "Figure 1. Number of alive nodes versus simulation round in the baseline scenario; lines show means over 30 paired replications and bands show normal-approximation 95% intervals.", True)

    set_table_row(tables[8], 0, ["Algorithm", "FND, rounds", "HND, rounds", "LND, rounds", "ΔLND vs LEACH"])
    for i, alg in enumerate(ALGORITHMS, start=1):
        delta = "baseline" if alg == "LEACH" else f"{100*(base_means[alg]['lnd']/base_means['LEACH']['lnd']-1):+.1f}%"
        set_table_row(tables[8], i, [
            alg,
            fmt_mean_ci(sr("fnd", alg), 1),
            fmt_mean_ci(sr("hnd", alg), 1),
            fmt_mean_ci(sr("lnd", alg), 1),
            delta,
        ])
    fnd_l_km = stat_row("fnd", "LEACH", "K-Means")
    hnd_l_f = stat_row("hnd", "LEACH", "FCM")
    lnd_l_k = stat_row("lnd", "LEACH", "K-Means")
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Заполнить Table 8"),
        f"Различия LEACH-K-Means по FND (p_Holm={fmt_p(fnd_l_km['p_holm'])}, r_rb={fnd_l_km['effect_rank_biserial']:.3f}), "
        f"LEACH-FCM по HND (p_Holm={fmt_p(hnd_l_f['p_holm'])}, r_rb={hnd_l_f['effect_rank_biserial']:.3f}) и "
        f"LEACH-K-Means по LND (p_Holm={fmt_p(lnd_l_k['p_holm'])}, r_rb={lnd_l_k['effect_rank_biserial']:.3f}) были статистически подтверждены."
    )

    put_picture_in_placeholder(tables[9], FIGURES / "fig_residual_energy.png", "Residual network energy versus round")
    set_paragraph_text(find_paragraph(doc, "Figure 2."), "Figure 2. Mean residual network energy versus simulation round with 95% confidence bands.", True)

    base_runs = run_df[(run_df["scenario"] == "S0") & (run_df["level"] == "baseline")]
    base_rounds = round_df[(round_df["scenario"] == "S0") & (round_df["level"] == "baseline")]
    milestone_energy: dict[str, dict[str, tuple[float, float, float]]] = {alg: {} for alg in ALGORITHMS}
    cv_to_hnd: dict[str, tuple[float, float, float]] = {}
    for alg in ALGORITHMS:
        runs_alg = base_runs[base_runs["algorithm"] == alg]
        for metric in ("fnd", "hnd"):
            values = []
            for _, row in runs_alg.iterrows():
                q = base_rounds[
                    (base_rounds["algorithm"] == alg)
                    & (base_rounds["replication"] == row["replication"])
                    & (base_rounds["round"] == int(row[metric]))
                ]
                values.append(float(q.iloc[0]["residual_energy_j"]))
            arr = np.asarray(values)
            lo, hi = bootstrap_mean_ci(arr, seed=20260825 + len(alg) + len(metric))
            milestone_energy[alg][metric] = (float(arr.mean()), lo, hi)
        cv_values = []
        for _, row in runs_alg.iterrows():
            q = base_rounds[
                (base_rounds["algorithm"] == alg)
                & (base_rounds["replication"] == row["replication"])
                & (base_rounds["round"] >= 1)
                & (base_rounds["round"] <= row["hnd"])
            ]["cluster_size_cv_round"].dropna()
            cv_values.append(float(q.mean()))
        arr = np.asarray(cv_values)
        lo, hi = bootstrap_mean_ci(arr, seed=20260825 + len(alg))
        cv_to_hnd[alg] = (float(arr.mean()), lo, hi)

    set_table_row(tables[10], 0, ["Algorithm", "Residual E at FND, J", "Residual E at HND, J", "Total consumed, J", "Energy / packet, J"])
    for i, alg in enumerate(ALGORITHMS, start=1):
        ef = milestone_energy[alg]["fnd"]
        eh = milestone_energy[alg]["hnd"]
        set_table_row(tables[10], i, [
            alg,
            f"{ef[0]:.2f} ({ef[1]:.2f}-{ef[2]:.2f})",
            f"{eh[0]:.2f} ({eh[1]:.2f}-{eh[2]:.2f})",
            f"{sr('total_energy_consumed_j',alg)['mean']:.2f}",
            fmt_mean_ci(sr("energy_per_delivered_packet_j", alg), scientific=True),
        ])
    energy_text = (
        f"FCM показал минимальную среднюю энергию на доставленный пакет ({base_means['FCM']['energy_per_delivered_packet_j']:.3e} J), "
        f"что на {epp_fcm_reduction:.1f}% ниже LEACH; различие LEACH-FCM подтверждено "
        f"(p_Holm={fmt_p(stat_row('energy_per_delivered_packet_j','LEACH','FCM')['p_holm'])}, "
        f"r_rb={stat_row('energy_per_delivered_packet_j','LEACH','FCM')['effect_rank_biserial']:.3f}). Различие FCM и "
        f"K-Means по этой метрике не достигло 0.05 после коррекции (p_Holm={fmt_p(stat_row('energy_per_delivered_packet_j','K-Means','FCM')['p_holm'])}). "
        "Суммарное потребление равно 50 J у всех методов, поскольку все запуски продолжались до LND; поэтому эта величина сама по себе не различает эффективность."
    )
    insert_paragraph_after_table(tables[10], energy_text)

    put_picture_in_placeholder(tables[11], FIGURES / "fig_ch_assignment_distribution.png", "Distribution of normalized cluster-head assignment counts")
    set_paragraph_text(find_paragraph(doc, "Figure 3."), "Figure 3. Distribution of node-level CH assignment counts normalized by the within-run mean across 30 baseline replications.", True)
    put_picture_in_placeholder(tables[12], FIGURES / "fig_cluster_size_cv_to_hnd.png", "Cluster-size coefficient of variation before HND")
    set_paragraph_text(find_paragraph(doc, "Figure 4."), "Figure 4. Mean cluster-size coefficient of variation with 95% bands, restricted to rounds observed in all 30 runs before the earliest HND for each algorithm.", True)

    base_ch = ch_df[(ch_df["scenario"] == "S0") & (ch_df["level"] == "baseline")]
    set_table_row(tables[13], 0, ["Algorithm", "JFI_CH", "CV_CH", "Mean CV_size to HND", "Median CH count/node"])
    for i, alg in enumerate(ALGORITHMS, start=1):
        cvh = cv_to_hnd[alg]
        pooled_median = base_ch[base_ch["algorithm"] == alg]["ch_count"].median()
        set_table_row(tables[13], i, [
            alg,
            fmt_mean_ci(sr("jain_ch_fairness", alg), 3),
            fmt_mean_ci(sr("ch_cv", alg), 3),
            f"{cvh[0]:.3f} ({cvh[1]:.3f}-{cvh[2]:.3f})",
            f"{pooled_median:.0f}",
        ])
    fairness_text = (
        f"LEACH обеспечил максимальный JFI_CH {base_means['LEACH']['jain_ch_fairness']:.3f} и минимальный CV_CH "
        f"{base_means['LEACH']['ch_cv']:.3f}; его преимущество по JFI над K-Means подтверждено "
        f"(p_Holm={fmt_p(stat_row('jain_ch_fairness','LEACH','K-Means')['p_holm'])}, "
        f"r_rb={stat_row('jain_ch_fairness','LEACH','K-Means')['effect_rank_biserial']:.3f}). До HND средний CV размеров "
        f"кластеров также был ниже у LEACH ({cv_to_hnd['LEACH'][0]:.3f}), чем у FCM ({cv_to_hnd['FCM'][0]:.3f}) и "
        f"K-Means ({cv_to_hnd['K-Means'][0]:.3f}); минимизация SSE не гарантировала равенства кластеров по числу узлов."
    )
    set_paragraph_text(find_paragraph(doc, "При интерпретации этой таблицы важно не смешивать"), fairness_text)

    put_picture_in_placeholder(tables[14], FIGURES / "fig_s1_hnd.png", "HND sensitivity to number of nodes")
    set_paragraph_text(find_paragraph(doc, "Figure 5."), "Figure 5. HND as a function of the number of sensor nodes in a fixed 100×100 m area (mean and bootstrap 95% CI).", True)
    s1 = summary[(summary["scenario"] == "S1") & (summary["metric"] == "hnd")]
    s1_50_f = s1[(s1["level"] == "N=50") & (s1["algorithm"] == "FCM")].iloc[0]
    s1_500_k = s1[(s1["level"] == "N=500") & (s1["algorithm"] == "K-Means")].iloc[0]
    set_paragraph_text(
        find_paragraph(doc, "Для каждого N необходимо показать"),
        f"В S1 геометрические методы превосходили LEACH по HND при всех N. FCM лидировал при N=50, 100 и 200 "
        f"(например, {fmt_round(s1_50_f['mean'])} раунда при N=50), тогда как при N=500 лидер сменился на K-Means "
        f"({fmt_round(s1_500_k['mean'])}, 95% CI {fmt_round(s1_500_k['ci95_low'])}-{fmt_round(s1_500_k['ci95_high'])}). "
        "Рост N при фиксированной площади не снижал HND, поскольку вместе с плотностью росло целевое число CH."
    )

    put_picture_in_placeholder(tables[15], FIGURES / "fig_s2_hnd.png", "HND sensitivity to deployment area")
    set_paragraph_text(find_paragraph(doc, "Figure 6."), "Figure 6. HND as a function of deployment-area side length (mean and bootstrap 95% CI).", True)
    put_picture_in_placeholder(tables[16], FIGURES / "fig_s4_hnd.png", "HND sensitivity to base-station location")
    set_paragraph_text(find_paragraph(doc, "Figure 7."), "Figure 7. HND for center, edge, and outside base-station locations.", True)
    set_paragraph_text(
        find_paragraph(doc, "Этот анализ особенно важен для проверки гипотезы"),
        "Увеличение стороны области с 50 до 300 м резко уменьшило HND всех методов: у лучшего метода он снизился с 1222.2 до 109.9 раунда. "
        "FCM лидировал при 50, 200 и 300 м, а K-Means - при 100 м. Перенос BS из центра наружу снизил лучший HND с 1218.2 до 1053.2 раунда; "
        "относительное снижение энергии на пакет геометрического лидера по сравнению с LEACH уменьшилось с 18.4% в центре до 13.2% при внешней BS. "
        "Следовательно, ожидаемое монотонное усиление преимущества геометрической кластеризации с расстоянием не подтверждено."
    )

    put_picture_in_placeholder(tables[17], FIGURES / "fig_s3_hnd.png", "HND sensitivity to target CH fraction")
    set_paragraph_text(find_paragraph(doc, "Figure 8."), "Figure 8. HND as a function of target cluster-head fraction p (mean and bootstrap 95% CI).", True)
    set_paragraph_text(
        find_paragraph(doc, "Ожидается U-образный или компромиссный характер зависимости"),
        "В исследованном диапазоне оптимум HND зависел от алгоритма: для K-Means и FCM максимум наблюдался при p=0.03 "
        "(1059.97 и 1064.20 раунда соответственно), тогда как LEACH достиг локального максимума при p=0.07 (940.90 раунда). "
        "При p=0.10 HND снизился у всех методов, что согласуется с ростом числа дальних передач CH-to-BS."
    )

    # Add the two sensitivity scenarios that had no placeholders in the skeleton.
    computational_heading = find_paragraph(doc, "6.7. Computational cost")
    set_paragraph_text(computational_heading, "6.8. Computational cost", True)
    stats_heading = find_paragraph(doc, "6.8. Statistical significance")
    set_paragraph_text(stats_heading, "6.9. Statistical significance and effect sizes", True)
    anchor = find_paragraph(doc, "В исследованном диапазоне оптимум HND")
    new_heading = insert_paragraph_after(anchor, "6.7. Sensitivity to initial energy and density-preserving scaling", "Heading 2")
    s5_text = insert_paragraph_after(
        new_heading,
        "В S5 HND масштабировался почти линейно с начальной энергией: FCM лидировал при E0=0.25, 0.5 и 1.0 J "
        "со средними 527.3, 1059.3 и 2098.0 раунда. В S6 при постоянной плотности увеличение масштаба сети сокращало HND: "
        "лучший результат снизился с 1127.7 раунда при N=50 и стороне 70.7 м до 391.5 раунда при N=400 и стороне 200 м. "
        "Это показывает, что сохранение плотности не компенсирует увеличение абсолютных расстояний до внешней BS."
    )
    fig9 = insert_paragraph_after(s5_text)
    add_picture(fig9, FIGURES / "fig_s5_hnd.png", "HND sensitivity to initial node energy")
    cap9 = insert_paragraph_after(fig9, "Figure 9. HND as a function of initial node energy E0 (mean and bootstrap 95% CI).")
    cap9.paragraph_format.keep_with_next = False
    fig10 = insert_paragraph_after(cap9)
    add_picture(fig10, FIGURES / "fig_s6_hnd.png", "HND under density-preserving scaling")
    cap10 = insert_paragraph_after(fig10, "Figure 10. HND under density-preserving scaling of node count and deployment area (mean and bootstrap 95% CI).")
    for cap in (cap9, cap10):
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in cap.runs:
            set_run_font(run, size=8.5)
            run.italic = True

    # Computational cost table: end-to-end simulation timing per round.
    runtime_per_round: dict[str, float] = {}
    for alg in ALGORITHMS:
        q = base_runs[base_runs["algorithm"] == alg]
        runtime_per_round[alg] = float(np.median(q["runtime_s"] / q["rounds_executed"]))
    base_runtime = runtime_per_round["LEACH"]
    fcm_iter = float(np.median(
        base_runs[base_runs["algorithm"] == "FCM"]["fcm_iterations_total"]
        / base_runs[base_runs["algorithm"] == "FCM"]["rounds_executed"]
    ))
    set_table_row(tables[18], 0, ["Algorithm", "Median simulation time/round", "Iterations/settings", "Memory order", "Relative overhead"])
    set_table_row(tables[18], 1, ["LEACH", f"{runtime_per_round['LEACH']*1000:.3f} ms", "N/A", "O(N+k)", "baseline"])
    set_table_row(tables[18], 2, ["K-Means", f"{runtime_per_round['K-Means']*1000:.3f} ms", "n_init=10; iter. not logged", "O(Nk)", f"{runtime_per_round['K-Means']/base_runtime:.2f}×"])
    set_table_row(tables[18], 3, ["FCM", f"{runtime_per_round['FCM']*1000:.3f} ms", f"median {fcm_iter:.1f}/round", "O(Nk) memberships", f"{runtime_per_round['FCM']/base_runtime:.2f}×"])
    comp_text = (
        f"Медианное end-to-end время одного раунда составило {runtime_per_round['LEACH']*1000:.3f} ms для LEACH, "
        f"{runtime_per_round['K-Means']*1000:.3f} ms для K-Means и {runtime_per_round['FCM']*1000:.3f} ms для FCM. "
        "Показатель включает clustering и общую модель коммуникации, поэтому не является изолированным benchmark ядра алгоритма. "
        "Несмотря на медиану 101.8 FCM-итерации на раунд, векторизация NumPy и кэширование неизменных alive masks сделали FCM быстрее K-Means в данной реализации."
    )
    insert_paragraph_after_table(tables[18], comp_text)

    metric_labels = [
        ("FND", "fnd"), ("HND", "hnd"), ("LND", "lnd"),
        ("JFI_CH", "jain_ch_fairness"), ("Energy/packet", "energy_per_delivered_packet_j"),
    ]
    set_table_row(tables[19], 0, ["Metric", "Friedman p", "LEACH-KM p_Holm / r_rb", "LEACH-FCM p_Holm / r_rb", "KM-FCM p_Holm / r_rb"])
    for i, (label, metric) in enumerate(metric_labels, start=1):
        fr = stat_row(metric)
        pair_values = []
        for a, b in (("LEACH", "K-Means"), ("LEACH", "FCM"), ("K-Means", "FCM")):
            row = stat_row(metric, a, b)
            pair_values.append(f"{fmt_p(row['p_holm'])} / {row['effect_rank_biserial']:+.3f}")
        set_table_row(tables[19], i, [label, fmt_p(fr["p_raw"]), *pair_values])
    stats_text = (
        "Omnibus-тест Friedman был значим для всех пяти основных baseline-метрик. После Holm correction различия LEACH с "
        "обоими геометрическими методами сохранялись для FND, HND, LND, JFI_CH и Energy/packet. K-Means и FCM не различались "
        f"по FND (p_Holm={fmt_p(stat_row('fnd','K-Means','FCM')['p_holm'])}), JFI_CH "
        f"(p_Holm={fmt_p(stat_row('jain_ch_fairness','K-Means','FCM')['p_holm'])}) и Energy/packet "
        f"(p_Holm={fmt_p(stat_row('energy_per_delivered_packet_j','K-Means','FCM')['p_holm'])}), но различались по HND и LND."
    )
    insert_paragraph_after_table(tables[19], stats_text)

    set_paragraph_text(
        find_paragraph(doc, "Discussion должен отвечать"),
        "Результаты выявили не единого победителя, а разделение по фазам жизненного цикла. Механизм ротации определял stability period и fairness, "
        "тогда как геометрическая компактность определяла полезную энергоэффективность и позднее выживание сети."
    )
    set_paragraph_text(
        find_paragraph(doc, "Если K-Means показывает снижение коммуникационной энергии"),
        f"K-Means уменьшил среднее расстояние member-to-CH с {base_means['LEACH']['mean_intra_cluster_distance_m']:.2f} до "
        f"{base_means['K-Means']['mean_intra_cluster_distance_m']:.2f} м ({intra_km_reduction:.1f}%), что снизило Energy/packet и "
        f"увеличило HND/LND. Одновременно FND сократился на {100*(1-base_means['K-Means']['fnd']/base_means['LEACH']['fnd']):.1f}%: "
        "статическая геометрия многократно назначала CH узлы около центроидов, и первые из них быстро истощались. После их смерти "
        "reclustering переносил роль CH, что объясняет сочетание раннего FND с поздним LND."
    )
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] После эксперимента заменить условные"),
        f"По сравнению с LEACH K-Means увеличил HND на {100*(base_means['K-Means']['hnd']/base_means['LEACH']['hnd']-1):.1f}% "
        f"и LND на {lnd_km_gain:.1f}%, но снизил JFI_CH на {100*(1-base_means['K-Means']['jain_ch_fairness']/base_means['LEACH']['jain_ch_fairness']):.1f}%. "
        "Этот trade-off непосредственно мотивирует energy-aware выбор физического CH внутри геометрически найденного кластера."
    )
    set_paragraph_text(
        find_paragraph(doc, "FCM следует обсуждать через soft memberships"),
        f"FCM дал минимальную Energy/packet и максимальный HND, превосходя K-Means в среднем на "
        f"{base_means['FCM']['hnd']-base_means['K-Means']['hnd']:.2f} раунда (p_Holm={fmt_p(stat_row('hnd','K-Means','FCM')['p_holm'])}, "
        f"r_rb={stat_row('hnd','K-Means','FCM')['effect_rank_biserial']:.3f}). При этом K-Means имел LND на "
        f"{base_means['K-Means']['lnd']-base_means['FCM']['lnd']:.2f} раунда выше (p_Holm={fmt_p(stat_row('lnd','K-Means','FCM')['p_holm'])}). "
        "По Energy/packet различие между ними не было значимым. Следовательно, fuzzy memberships изменили форму деградации сети, "
        "но не обеспечили отдельного выигрыша по полезной энергетической стоимости."
    )
    set_paragraph_text(
        find_paragraph(doc, "LEACH необходимо оценивать с учётом двух противоположных эффектов"),
        f"LEACH обеспечил наиболее поздний FND ({fmt_round(base_means['LEACH']['fnd'])}) и лучшую temporal fairness "
        f"(JFI_CH={base_means['LEACH']['jain_ch_fairness']:.3f}), подтверждая эффект ротации. Цена этого преимущества - среднее "
        f"расстояние member-to-CH {base_means['LEACH']['mean_intra_cluster_distance_m']:.2f} м, Energy/packet "
        f"{base_means['LEACH']['energy_per_delivered_packet_j']:.3e} J и меньшие HND/LND. Поэтому LEACH предпочтителен, когда "
        "критичны stability period, распределённость и низкий вычислительный overhead, но не максимальная поздняя lifetime."
    )

    best_p: dict[str, str] = {}
    s3 = summary[(summary["scenario"] == "S3") & (summary["metric"] == "hnd")]
    for alg in ALGORITHMS:
        g = s3[s3["algorithm"] == alg]
        best_p[alg] = str(g.loc[g["mean"].idxmax(), "level"])
    set_table_row(tables[20], 0, ["Criterion", "LEACH", "K-Means", "FCM", "Практическое значение"])
    set_table_row(tables[20], 1, ["Spatial compactness", f"{base_means['LEACH']['mean_intra_cluster_distance_m']:.2f} m", f"{base_means['K-Means']['mean_intra_cluster_distance_m']:.2f} m (best)", f"{base_means['FCM']['mean_intra_cluster_distance_m']:.2f} m", "Member-to-CH energy"])
    set_table_row(tables[20], 2, ["Temporal CH fairness", f"JFI {base_means['LEACH']['jain_ch_fairness']:.3f} (best)", f"JFI {base_means['K-Means']['jain_ch_fairness']:.3f}", f"JFI {base_means['FCM']['jain_ch_fairness']:.3f}", "Premature node death"])
    set_table_row(tables[20], 3, ["Lifetime", "Best FND", "Best LND", "Best HND", "Phase-specific choice"])
    set_table_row(tables[20], 4, ["Measured runtime/round", "1.00×", f"{runtime_per_round['K-Means']/base_runtime:.2f}×", f"{runtime_per_round['FCM']/base_runtime:.2f}×", "Implementation-level cost"])
    set_table_row(tables[20], 5, ["Need for BS/global info", "Low/medium", "High", "High", "Control traffic omitted"])
    set_table_row(tables[20], 6, ["Best tested p by HND", best_p["LEACH"], best_p["K-Means"], best_p["FCM"], "Requires deployment tuning"])
    set_paragraph_text(
        find_paragraph(doc, "Итоговый вывод желательно формулировать условно по сценарию"),
        "Практический выбор зависит от приоритетной фазы жизненного цикла: LEACH предпочтителен для предотвращения ранней смерти и равномерной нагрузки; "
        "FCM - для максимизации HND и минимизации энергии на доставленный пакет; K-Means - для максимизации LND и пространственной компактности. "
        "Смена лидера между K-Means и FCM в S1-S6 показывает, что небольшие различия между геометрическими методами не следует обобщать вне исследованной конфигурации."
    )

    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Если в финальной реализации будет моделироваться"),
        "Control-plane overhead не моделировался. Поэтому сравнение отражает data-plane controlled baseline и не учитывает advertisement, join и schedule messages; "
        "это особенно благоприятное допущение для централизованных K-Means/FCM, которым требуется глобальная информация."
    )
    set_paragraph_text(
        find_paragraph(doc, "В работе разработан воспроизводимый экспериментальный протокол"),
        "В работе реализован и выполнен воспроизводимый экспериментальный протокол сравнения LEACH, K-Means и Fuzzy C-Means. "
        "Дизайн включает 23 конфигурации, 30 парных повторов, единую first-order radio model, FND/HND/LND, энергетические показатели, "
        "fairness назначения CH, баланс кластеров, вычислительную стоимость и sensitivity analysis. Все 2070 запусков завершились LND до 5000 раундов."
    )
    set_paragraph_text(
        find_paragraph(doc, "[ПОМЕТКА АВТОРУ — удалить/обновить перед подачей] Добавить финальный абзац"),
        f"Baseline выявил фазовый trade-off: LEACH максимизировал FND ({fmt_round(base_means['LEACH']['fnd'])}) и JFI_CH "
        f"({base_means['LEACH']['jain_ch_fairness']:.3f}), FCM максимизировал HND ({fmt_round(base_means['FCM']['hnd'])}) и минимизировал "
        f"Energy/packet ({base_means['FCM']['energy_per_delivered_packet_j']:.3e} J), а K-Means максимизировал LND "
        f"({fmt_round(base_means['K-Means']['lnd'])}). Главные различия с LEACH выдержали Holm correction и имели крупные rank-biserial effects. "
        "Результаты sensitivity analysis не поддерживают универсального лидера между K-Means и FCM и указывают на необходимость energy-aware ротации CH в следующем поколении centroid-based методов."
    )
    set_paragraph_text(
        find_paragraph(doc, "Основной риск внутренней валидности связан"),
        "Основной риск внутренней валидности связан с различиями реализации. Он снижается общей EnergyModel, paired topologies, одинаковым stopping rule, "
        "детерминированными seeds, smoke-прогоном и успешным завершением полного pipeline. Эти меры не исключают программных ошибок полностью; независимая реализация "
        "симулятора и аппаратная валидация не выполнялись. Наиболее чувствительные элементы - fallback LEACH при пустом CH set, mapping centroid-to-physical node "
        "и нормировка memberships FCM."
    )
    set_paragraph_text(find_paragraph(doc, "Table 13. Итоговый trade-off"), "Table 13. Итоговый практический trade-off.", True)

    # Update the reproducibility appendix to match actual output names.
    appendix_rows = [
        ["Файл / артефакт", "Фактическое содержимое"],
        ["config.json", "Все radio/network/algorithm parameters и сценарии"],
        ["seeds.csv", "Scenario, level, replication, topology/algorithm seeds"],
        ["round_metrics.csv.gz", "Round-level curves для S0"],
        ["run_metrics.csv", "FND, HND, LND, energy, fairness, runtime per run"],
        ["samples/*.npz", "Baseline clustering snapshots"],
        ["statistics.csv", "Friedman, Wilcoxon-Holm, effects, paired CI"],
        ["figures/", "PNG/PDF publication figures"],
        ["README.md / README.ru.md", "Environment and exact reproduction command"],
    ]
    for i, row in enumerate(appendix_rows):
        set_table_row(tables[21], i, row)

    set_paragraph_text(
        find_paragraph(doc, "Все [RESULT] заменены"),
        "Все числовые плейсхолдеры заменены проверенными значениями из автоматического pipeline."
    )
    set_paragraph_text(
        find_paragraph(doc, "Все [ПОМЕТКА АВТОРУ] удалены"),
        "Все экспериментальные пометки автора заменены; остаются только поля, требующие авторских, журнальных и библиографических данных."
    )

    # Keep figure captions and section headings with the following content where appropriate.
    for p in doc.paragraphs:
        if p.style.name.startswith("Heading"):
            p.paragraph_format.keep_with_next = True
        if p.text.startswith("Figure ") or p.text.startswith("Table "):
            p.paragraph_format.keep_with_next = True

    # Ensure no experimental result placeholders remain.
    leftovers = []
    for p in doc.paragraphs:
        if "[RESULT]" in p.text:
            leftovers.append(p.text)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                if "[RESULT]" in cell.text:
                    leftovers.append(cell.text)
    if leftovers:
        raise RuntimeError(f"Unresolved result placeholders: {leftovers}")

    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
