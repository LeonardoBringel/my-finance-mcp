"""A synthetic ledger with planted recurring expenses and anomalies.

The rows run from January 2025 to October 2026, seen from TODAY. Noise
categories get random purchases with a unique description each, so they
never repeat by description, and a monthly total within 2% of a fixed
base, so they never stand out from their median. Everything else is
written by hand: the patterns the tools must find, and decoys that each
miss for a single reason. The expected answers below are worked out by
hand from the detection rules, never copied from the tools.
"""

import random
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import CategoryRow, TransactionRow
from my_finance_mcp.domain.category_types import flow_of

TODAY = date(2026, 10, 8)
LAST_MONTH = (2026, 10)
MONTHS = [(2025 + k // 12, k % 12 + 1) for k in range(22)]

_CATEGORY_TYPES = {
    "Mercado": "saida",
    "Transporte": "saida",
    "Farmácia": "saida",
    "Diversos": "saida",
    "Moradia": "saida",
    "Contas": "saida",
    "Saúde": "saida",
    "Assinaturas": "saida",
    "Lazer": "saida",
    "Restaurante": "saida",
    "Delivery": "saida",
    "Viagem": "saida",
    "Pet": "saida",
    "Educação": "saida",
    "Presentes": "saida",
    "Eletrônicos": "saida",
    "Salário": "entrada",
}
CATEGORIES = [
    CategoryRow(id=number, name=name, type=type, flow=flow_of(type))
    for number, (name, type) in enumerate(_CATEGORY_TYPES.items(), start=1)
]

# Monthly base of each noise category, in reais.
_NOISE_BASES = {
    "Mercado": 1200,
    "Transporte": 450,
    "Farmácia": 180,
    "Diversos": 900,
}

# description -> (amount_kind, paid_this_month, overdue_hint), with the
# default six closed months (April to September) and today the 8th.
RECURRING = {
    # 2800.00 every month on the 5th, so October is already paid.
    "Aluguel": ("fixo", True, False),
    # 600 and 620 in turns: deviation 10 over a mean of 610 is 1.6%, fixed
    # though not constant. Due on the 10th, still ahead of today.
    "Condomínio": ("fixo", False, False),
    # 180, 200 and 230 in turns: deviation 20.5 over 203.33 is 10%. Due on
    # the 15th; 8 is not past 15 + 5.
    "Enel": ("variavel", False, False),
    # 80 and 100 in turns: deviation 10 over 90 is 11%. Paid on the 6th.
    "Sabesp": ("variavel", True, False),
    # Paid on the 2nd every month but October: 8 is past 2 + 5.
    "Academia": ("fixo", False, True),
    "Netflix": ("fixo", True, False),
    # In exactly three months of the window, the fewest that count.
    "Barbearia": ("fixo", False, False),
}

_LOW = frozenset(
    {
        # 300 every month, so the MAD is zero and the spread is the floor of
        # 10% of the median, 30. The show puts March 180 over: score 6.0.
        ("2026-03", "Lazer", "acima_do_padrao"),
        # The first spending of the category, above 100.
        ("2026-06", "Viagem", "gasto_novo"),
    }
)
_MEDIUM = _LOW | {
    # 200 and 260 in turns: median 230, MAD 30, spread 1.4826 x 30 = 44.48.
    # May spends 360, 130 over: score 2.92, flagged from 2.5 down.
    ("2026-05", "Restaurante", "acima_do_padrao"),
}
_HIGH = _MEDIUM | {
    # 160 and 240 in turns: median 200, MAD 40, spread 59.30. August spends
    # 320, 120 over: score 2.02, flagged only at 1.5.
    ("2026-08", "Delivery", "acima_do_padrao"),
}
ANOMALIES = {"baixa": _LOW, "media": _MEDIUM, "alta": _HIGH}

# Descriptions that must never be listed as recurring, and categories that
# must never be flagged; build_patterns_dataset says why for each one.
DECOY_DESCRIPTIONS = (
    "Notebook",
    "Spotify",
    "SPOTIFY",
    "spotify",
    "Padaria Central",
    "Salário",
)
DECOY_CATEGORIES = ("Pet", "Educação", "Presentes", "Salário")


@dataclass(frozen=True)
class PatternsDataset:
    categories: list[CategoryRow]
    rows: tuple[TransactionRow, ...]
    recurring: dict[str, tuple[str, bool, bool]]
    anomalies: dict[str, frozenset[tuple[str, str, str]]]


class _Ledger:
    """Collects rows with sequential ids."""

    def __init__(self) -> None:
        self._by_name = {c.name: c for c in CATEGORIES}
        self.rows: list[TransactionRow] = []

    def add(
        self,
        category: str,
        day: date,
        value: str | Decimal,
        description: str,
        installment: tuple[str, int, int] | None = None,
    ) -> None:
        found = self._by_name[category]
        group, number, total = installment or (None, None, None)
        self.rows.append(
            TransactionRow(
                id=len(self.rows) + 1,
                year=day.year,
                date=day,
                value=Decimal(value),
                description=description,
                category_id=found.id,
                category_name=found.name,
                category_type=found.type,
                flow=found.flow,
                installment_group=group,
                installment_number=number,
                installment_total=total,
            )
        )


def _index(year: int, month: int) -> int:
    """A month counter, so patterns can alternate month by month."""
    return year * 12 + month - 1


def _add_noise(ledger: _Ledger) -> None:
    """Two to four purchases a month per noise category."""
    rng = random.Random(7)
    for year, month in MONTHS:
        for category, base in _NOISE_BASES.items():
            # Within 2% of the base, a month exceeds the median by less than
            # 5% of it, far from the 30% an anomaly needs.
            total = rng.randint(base * 98, base * 102)  # cents
            count = rng.randint(2, 4)
            cuts = sorted(rng.sample(range(1, total), count - 1))
            for low, high in zip([0, *cuts], [*cuts, total]):
                ledger.add(
                    category,
                    date(year, month, rng.randint(1, 28)),
                    Decimal(high - low) / 100,
                    f"{category} {len(ledger.rows) + 1}",
                )


def _add_recurring(ledger: _Ledger) -> None:
    """The bills and subscriptions listed in RECURRING.

    Moradia, Contas, Assinaturas and Saúde never spend 50 reais above
    their median, so none of them is ever flagged as an anomaly.
    """
    for year, month in MONTHS:
        turn = _index(year, month)
        ledger.add("Moradia", date(year, month, 5), "2800.00", "Aluguel")
        ledger.add(
            "Moradia",
            date(year, month, 10),
            ("600.00", "620.00")[turn % 2],
            "Condomínio",
        )
        ledger.add(
            "Contas",
            date(year, month, 15),
            ("180.00", "200.00", "230.00")[turn % 3],
            "Enel",
        )
        ledger.add(
            "Contas",
            date(year, month, 6),
            ("80.00", "100.00")[turn % 2],
            "Sabesp",
        )
        ledger.add("Assinaturas", date(year, month, 3), "55.90", "Netflix")
        if (year, month) != LAST_MONTH:
            ledger.add("Saúde", date(year, month, 2), "120.00", "Academia")
    # Diversos spends about 900 a month, so 60 more stays far below 30% of
    # its median.
    for month in (4, 6, 8):
        ledger.add("Diversos", date(2026, month, 20), "60.00", "Barbearia")


def _add_anomalies(ledger: _Ledger) -> None:
    """The spending listed in ANOMALIES.

    The monthly rows carry the month in the description, so they never
    repeat as a recurring expense. A spike enters the baseline of the next
    six months only once, so their median does not drop and their usual
    spending stays less than 50 reais above it.
    """
    for year, month in MONTHS:
        turn = _index(year, month)
        day = date(year, month, 7)
        label = f"{month:02d}/{year}"
        ledger.add("Lazer", day, "300.00", f"Lazer {label}")
        ledger.add(
            "Restaurante",
            day,
            ("200.00", "260.00")[turn % 2],
            f"Restaurante {label}",
        )
        ledger.add(
            "Delivery",
            day,
            ("160.00", "240.00")[turn % 2],
            f"Delivery {label}",
        )
    ledger.add("Lazer", date(2026, 3, 21), "180.00", "Show")
    ledger.add("Restaurante", date(2026, 5, 16), "160.00", "Aniversário")
    ledger.add("Delivery", date(2026, 8, 22), "80.00", "Pedido grande")
    ledger.add("Viagem", date(2026, 6, 18), "1200.00", "Passagem aérea")


def _add_decoys(ledger: _Ledger) -> None:
    """Rows built to be missed, each for a single reason."""
    for year, month in MONTHS:
        turn = _index(year, month)
        day = date(year, month, 7)
        label = f"{month:02d}/{year}"
        # The same description every month, but an installment: it already
        # has its own schedule and is never a recurring expense.
        if (year, month) >= (2025, 6):
            ledger.add(
                "Eletrônicos",
                date(year, month, 12),
                "250.00",
                "Notebook",
                ("notebook", turn - _index(2025, 6) + 1, 17),
            )
        # One subscription spelled three ways in turns: any six months have
        # each spelling twice, short of the three months a spelling needs.
        ledger.add(
            "Assinaturas",
            date(year, month, 4),
            "21.90",
            ("Spotify", "SPOTIFY", "spotify")[turn % 3],
        )
        # Income repeats every month and spikes in April, but only expenses
        # recur or stand out.
        ledger.add("Salário", date(year, month, 5), "8000.00", "Salário")
        ledger.add("Pet", day, "100.00", f"Pet {label}")
        ledger.add("Educação", day, "2000.00", f"Escola {label}")
    ledger.add("Salário", date(2026, 4, 20), "12000.00", "Bônus")
    # In two months of the window, one short of three; the months before the
    # window do not count. Mercado spends about 1200, so 80 more stays far
    # below 30% of its median.
    for month in (1, 2, 3, 5, 8):
        ledger.add("Mercado", date(2026, month, 9), "80.00", "Padaria Central")
    # Pet spends 100 every month, so the spread is the floor of 20. June is
    # 40 over: score 2.0 and 40% of the median, but under 50 reais.
    ledger.add("Pet", date(2026, 6, 15), "40.00", "Vacina")
    # Educação spends 2000 every month, so the spread is 200. July is 580
    # over: score 2.9 and over 50 reais, but 29% of the median.
    ledger.add("Educação", date(2026, 7, 15), "580.00", "Material escolar")
    # December alone gives Presentes three months of history by March, with
    # a zero median. March is new spending, but under 100.
    ledger.add("Presentes", date(2025, 12, 20), "120.00", "Natal")
    ledger.add("Presentes", date(2026, 3, 14), "60.00", "Lembrança")


def build_patterns_dataset() -> PatternsDataset:
    """The same ledger and expected answers on every call."""
    ledger = _Ledger()
    _add_noise(ledger)
    _add_recurring(ledger)
    _add_anomalies(ledger)
    _add_decoys(ledger)
    return PatternsDataset(
        categories=list(CATEGORIES),
        rows=tuple(ledger.rows),
        recurring=dict(RECURRING),
        anomalies=dict(ANOMALIES),
    )
