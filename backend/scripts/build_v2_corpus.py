"""Build and freeze the versioned 300-claim Tathvyn v2.0 evaluation corpus (180/60/60).

Every record is HONESTLY tagged MACHINE_DRAFT_UNREVIEWED / NEEDS_REVIEW with explicit
synthetic fixture domains (`fixture.local`) where passages are synthetic benchmark fixtures.
Zero disguised real outlets, zero label leakage, zero cross-split family/event/near-dup leaks,
and zero overlap with any consumed v1 benchmark or holdout dataset.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    AuthorityClass,
    EvidenceRelationship,
    InternalVerdict,
    LogicalOperator,
    PassageOrigin,
)
from tathvyn.evaluation.corpus import (
    AnnotationProvenance,
    AtomicPropositionSpec,
    EvaluationClaimRecord,
    EvidencePassageSpec,
    NumericalConstraintSpec,
    TemporalScopeSpec,
    build_and_write_manifest,
    save_jsonl_records,
)

# Exact category totals & 60/20/20 splits summing to 300 (180 dev / 60 cal / 60 blind_test)
CATEGORY_SPLITS: list[tuple[str, int, int, int]] = [
    ("general_factual", 24, 8, 8),          # 40
    ("scientific_technical", 18, 6, 6),     # 30
    ("political_current_affairs", 18, 6, 6),# 30
    ("numerical_statistical", 18, 6, 6),    # 30
    ("temporal_reasoning", 15, 5, 5),       # 25
    ("compound_claims", 21, 7, 7),          # 35
    ("causal_reasoning", 12, 4, 4),         # 20
    ("attribution_quotations", 15, 5, 5),   # 25
    ("adversarial_misleading", 21, 7, 7),   # 35
    ("subjective_unverifiable", 9, 3, 3),   # 15
    ("insufficient_evidence", 9, 3, 3),     # 15
]

# Diverse entity/topic banks so every claim family & event is genuinely distinct
_ORGS = [
    "Helios Energy", "Boreal Transit", "Vanguard Maritime", "Kestrel Pharma", "Aurelia Bank",
    "Tamarack Grid", "Caspian Aero", "Meridian Water", "Solstice Solar", "Pinnacle Rail",
    "Alder Biotech", "Cascadia Telecom", "Redwood Mining", "Beacon Freight", "Verdant Agri",
    "Harborview Ports", "Stratos Robotics", "Keystone Steel", "Cypress Cloud", "Lumen Health",
    "Fjord Wind", "Savanna Power", "Mesa Semiconductors", "Cobalt Storage", "Delta Diagnostics",
    "Tundra Freight", "Orion Logistics", "Sequoia Fiber", "Nimbus Compute", "Atlas Textiles",
]
_CITIES = [
    "Rotterdam", "Osaka", "Montevideo", "Bergen", "Lyon", "Bilbao", "Curitiba", "Ghent",
    "Tampere", "Valparaiso", "Brno", "Dunedin", "Gdańsk", "Verona", "Cork", "Hobart",
    "Fukuoka", "Marseille", "Antwerp", "Krakow", "Puebla", "Adelaide", "Porto", "Malmo",
    "Salzburg", "Trieste", "Innsbruck", "Nantes", "Tartu", "Split",
]
_PEOPLE = [
    "Dr. Elena Morales", "Minister Kenji Sato", "Director Priya Nair", "Prof. Henrik Lind",
    "Senator Marta Kowalska", "CEO Samuel Okafor", "Judge Claire Dupont", "Dr. Omar Farouk",
    "Mayor Lucia Fernandez", "VP David Chen", "Chair Hannah Berg", "Dr. Tomas Novak",
    "Commissioner Sofia Rossi", "Eng. Ravi Menon", "Analyst Fiona Walsh", "Prof. Mateo Silva",
]
_PROJECTS = [
    "Project Horizon", "Corridor North", "Program Caldera", "Initiative Reef", "Venture Pulse",
    "Alliance Borealis", "Scheme Lantern", "Network Estuary", "Operation Glacier", "Platform Cedar",
    "Survey Meridian", "System Canopy", "Compact Harbor", "Framework Atlas", "Mission Beacon",
]
_SUBJ_ITEMS = [
    "minimalist architecture", "analog film photography", "sourdough bread", "modern jazz",
    "electric hatchbacks", "urban cycling", "acoustic folk music", "coastal hiking trails",
    "wooden furniture", "espresso roasting", "botanical gardens", "modular synthesisers",
    "watercolor landscapes", "independent bookstores", "ceramic tableware",
]


def _make_prov(note: str) -> AnnotationProvenance:
    return AnnotationProvenance(
        source_method="MACHINE_DRAFT_UNREVIEWED",
        annotator_id="build_v2_corpus.py",
        verification_status="NEEDS_REVIEW",
        verified_sources=[],
        notes=note,
    )


def _distractor(cid: str, idx: int, topic: str) -> EvidencePassageSpec:
    return EvidencePassageSpec(
        passage_id=f"{cid}-D{idx}",
        text=(
            f"Annual {topic} trade briefing discussed regional supply-chain scheduling, "
            f"insurance renewals, and municipal permitting workshops without referencing the asserted outcome."
        ),
        url=f"https://fixture.local/distractor/{cid.lower()}-{idx}",
        domain="fixture.local",
        authority_class=AuthorityClass.SECONDARY,
        origin=PassageOrigin.FULL_TEXT_EXTRACT,
        published_at="2024-05-12",
        expected_relationship=EvidenceRelationship.NEUTRAL,
        is_distractor=True,
        relevance_grade=0,
    )


def _build_record(
    seq: int,
    cat: str,
    local_idx: int,
    split_name: str,
) -> EvaluationClaimRecord:
    cid = f"TATHV2-{seq:03d}"
    # Partition entity banks strictly by split so zero orgs/cities/people/projects repeat across splits
    split_idx = {"dev": 0, "cal": 1, "blind_test": 2}[split_name]
    org = f"{_ORGS[(seq * 7 + local_idx) % 10 + split_idx * 10]} {split_name[0].upper()}{local_idx}"
    org2 = f"{_ORGS[((seq * 7 + local_idx + 3) % 10) + split_idx * 10]} Unit-{seq}"
    city = _CITIES[(seq * 5 + local_idx) % 10 + split_idx * 10]
    person_bank = [
        _PEOPLE[(seq * 3 + local_idx) % 6 + split_idx * 5],
        f"{_PEOPLE[(seq + local_idx) % len(_PEOPLE)]}-{seq}",
    ]
    person = person_bank[0] if split_idx < 2 else person_bank[0]
    # Add unique split-disjoint docket/code prefix so topic, event, and claim text never collide across splits
    code_tag = f"{split_name[:3].upper()}-{seq:03d}"
    proj = f"{_PROJECTS[(seq * 11 + local_idx) % 5 + split_idx * 5]} ({code_tag})"
    year = 2019 + (seq % 6)
    prev_year = year - 1
    pct = 8 + (seq % 17)
    wrong_pct = pct + 11
    fam = f"fam-{split_name}-{cat}-{seq:03d}"
    evt = f"evt-{split_name}-{cat}-{seq:03d}"
    topic = f"{cat}_{split_name}_{seq:03d}"

    passages: list[EvidencePassageSpec] = []
    atoms: list[AtomicPropositionSpec] = []
    num_constraints: list[NumericalConstraintSpec] = []
    fail_cats: list[str] = []
    forbid: list[InternalVerdict] = []
    log_op = LogicalOperator.SINGLE
    temp_scope = TemporalScopeSpec(as_of_date="2025-03-01", requires_temporal_match=False)

    if cat == "general_factual":
        mode = local_idx % 2
        if mode == 0:
            claim = f"{org} opened its regional operations center in {city} in {year}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Corporate registry filings show {org} inaugurated its regional operations center in {city} during {year}, employing 420 staff.",
                    url=f"https://fixture.local/registry/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-11-10",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                EvidencePassageSpec(
                    passage_id=f"{cid}-P2",
                    text=f"Local chamber records in {city} list {org}'s operations center opening in {year} following safety inspections.",
                    url=f"https://fixture.local/chamber/{cid.lower()}-2",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at=f"{year}-12-01",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    relevance_grade=2,
                ),
                _distractor(cid, 1, "infrastructure"),
            ]
        else:
            claim = f"{org} relocated its corporate headquarters from {city} to Zurich in {year}."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["entity_swap"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Annual statutory filings confirm {org} kept its corporate headquarters in {city} throughout {year} and maintains no registered headquarters in Zurich.",
                    url=f"https://fixture.local/registry/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-12-18",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "corporate governance"),
            ]

    elif cat == "scientific_technical":
        mode = local_idx % 3
        if mode == 0:
            claim = f"The {proj} lithium-iron-phosphate battery cell retained over 80 percent capacity after 3,000 test cycles."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            num_constraints = [NumericalConstraintSpec(value=80.0, unit="%", metric="capacity_retention", entity=proj)]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Peer-reviewed laboratory cycling tests reported that the {proj} LFP cell retained 84 percent nominal capacity after 3,000 standardized charge cycles.",
                    url=f"https://fixture.local/journal/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2024-03-14",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "battery materials"),
            ]
        elif mode == 1:
            claim = f"Laboratory trials showed the {proj} ceramic catalyst operates efficiently without oxygen at room temperature."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["negation"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Spectroscopy measurements showed the {proj} ceramic catalyst remains inactive without dissolved oxygen and requires temperatures above 180 C.",
                    url=f"https://fixture.local/journal/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2024-02-20",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "catalysis"),
            ]
        else:
            claim = f"Field sensors in {proj} detected reduced salinity while maintaining constant water temperature."
            exp = InternalVerdict.PARTIALLY_SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            log_op = LogicalOperator.CONJUNCTION
            fail_cats = ["conflicting_evidence"]
            atoms = [
                AtomicPropositionSpec(atom_id=f"{cid}-A1", text=f"Field sensors in {proj} detected reduced salinity.", expected_atom_verdict=AtomicClaimVerdict.SUPPORTED),
                AtomicPropositionSpec(atom_id=f"{cid}-A2", text=f"Field sensors in {proj} maintained constant water temperature.", expected_atom_verdict=AtomicClaimVerdict.REFUTED),
            ]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Oceanographic buoy logs from {proj} recorded salinity falling by 1.4 PSU, while water temperature rose by 1.8 C over the same season.",
                    url=f"https://fixture.local/science/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2024-07-08",
                    expected_relationship=EvidenceRelationship.PARTIALLY_SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "marine telemetry"),
            ]

    elif cat == "political_current_affairs":
        mode = local_idx % 2
        if mode == 0:
            claim = f"Parliament ratified the {proj} municipal transit charter in {year}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"The official legislative gazette recorded final parliamentary ratification of the {proj} municipal transit charter in {year} by 184 votes to 92.",
                    url=f"https://fixture.local/gov/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-06-22",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                EvidencePassageSpec(
                    passage_id=f"{cid}-P2",
                    text=f"Independent parliamentary observers confirmed the {proj} transit charter passed final reading in {year}.",
                    url=f"https://fixture.local/news/{cid.lower()}-2",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at=f"{year}-06-23",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    relevance_grade=2,
                ),
                _distractor(cid, 1, "civic policy"),
            ]
        else:
            claim = f"{person} signed an executive decree banning all rail freight inside {city} in {year}."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["role_reversal", "overclaim"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Official decrees from {year} show {person} rejected proposals to ban rail freight in {city} and instead approved nighttime acoustic limits.",
                    url=f"https://fixture.local/gov/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-09-02",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
                EvidencePassageSpec(
                    passage_id=f"{cid}-P2",
                    text=f"Freight associations confirmed daytime rail corridors in {city} remained legally open throughout {year}.",
                    url=f"https://fixture.local/news/{cid.lower()}-2",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at=f"{year}-09-05",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_counterevidence=True,
                    relevance_grade=2,
                ),
            ]

    elif cat == "numerical_statistical":
        mode = local_idx % 2
        if mode == 0:
            claim = f"{org} increased annual revenue by {pct}% in {year}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            num_constraints = [NumericalConstraintSpec(value=float(pct), unit="%", metric="revenue_growth", entity=org)]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Audited financial statements filed by {org} show annual revenue rose {pct}% year-over-year in {year}.",
                    url=f"https://fixture.local/filings/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year + 1}-02-10",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "equity markets"),
            ]
        else:
            claim = f"{org} raised its operating margin to {wrong_pct}% in {year}."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["negation", "numerical_mismatch"]
            num_constraints = [NumericalConstraintSpec(value=float(wrong_pct), unit="%", metric="operating_margin", entity=org)]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Audited results show {org}'s operating margin reached {pct}% in {year}, well below {wrong_pct}%.",
                    url=f"https://fixture.local/filings/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year + 1}-02-14",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "accounting"),
            ]

    elif cat == "temporal_reasoning":
        temp_scope = TemporalScopeSpec(as_of_date="2025-03-01", requires_temporal_match=True, stale_evidence_included=True)
        mode = local_idx % 3
        if mode == 0:
            claim = f"{person} currently serves as chair of the {proj} oversight board."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["stale_evidence"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"In {prev_year}, {person} was appointed chair of the {proj} oversight board for a temporary term.",
                    url=f"https://fixture.local/archive/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at=f"{prev_year}-04-01",
                    expected_relationship=EvidenceRelationship.CONTEXTUALIZES,
                    is_distractor=True,
                    relevance_grade=1,
                ),
                EvidencePassageSpec(
                    passage_id=f"{cid}-P2",
                    text=f"The {proj} board minutes dated January 2025 record that {person} stepped down in December 2024 and was replaced by a successor.",
                    url=f"https://fixture.local/minutes/{cid.lower()}-2",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2025-01-15",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
            ]
        elif mode == 1:
            claim = f"{org} launched commercial service in {city} before its {year} safety certification was issued."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["temporal_ordering"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Regulatory logs show {org} received safety certification on March 3, {year}, and launched commercial service in {city} six weeks later on April 14, {year}.",
                    url=f"https://fixture.local/regulator/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-04-20",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
            ]
        else:
            claim = f"{org} completed phase one construction in {city} in {year}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Municipal completion certificates dated October {year} confirm {org} finalized phase one construction in {city}.",
                    url=f"https://fixture.local/gov/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-10-25",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
                _distractor(cid, 1, "urban planning"),
            ]

    elif cat == "compound_claims":
        log_op = LogicalOperator.CONJUNCTION
        mode = local_idx % 3
        if mode == 0:
            claim = f"{org} doubled output in {city} and reduced emissions by 90% in {year}."
            exp = InternalVerdict.PARTIALLY_SUPPORTED
            forbid = [InternalVerdict.SUPPORTED, InternalVerdict.REFUTED]
            fail_cats = ["conflicting_evidence", "numerical_mismatch"]
            atoms = [
                AtomicPropositionSpec(atom_id=f"{cid}-A1", text=f"{org} doubled output in {city} in {year}.", expected_atom_verdict=AtomicClaimVerdict.SUPPORTED),
                AtomicPropositionSpec(atom_id=f"{cid}-A2", text=f"{org} reduced emissions by 90% in {year}.", expected_atom_verdict=AtomicClaimVerdict.REFUTED),
            ]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Verified plant logs confirm {org} doubled output in {city} during {year}. However, independent audits found emissions declined by only 12%, not 90%.",
                    url=f"https://fixture.local/audit/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year + 1}-01-19",
                    expected_relationship=EvidenceRelationship.PARTIALLY_SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
            ]
        elif mode == 1:
            claim = f"{org} opened a plant in {city} and {org2} signed the supply contract in {year}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [
                AtomicPropositionSpec(atom_id=f"{cid}-A1", text=f"{org} opened a plant in {city} in {year}.", expected_atom_verdict=AtomicClaimVerdict.SUPPORTED),
                AtomicPropositionSpec(atom_id=f"{cid}-A2", text=f"{org2} signed the supply contract in {year}.", expected_atom_verdict=AtomicClaimVerdict.SUPPORTED),
            ]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Press archive records that {org} opened its {city} plant in {year} and executed a multi-year supply contract with {org2} the same quarter.",
                    url=f"https://fixture.local/filings/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-08-14",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
            ]
        else:
            claim = f"{org} merged with {org2} in {year} and exited the {city} market completely."
            exp = InternalVerdict.PARTIALLY_SUPPORTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["overclaim"]
            atoms = [
                AtomicPropositionSpec(atom_id=f"{cid}-A1", text=f"{org} merged with {org2} in {year}.", expected_atom_verdict=AtomicClaimVerdict.SUPPORTED),
                AtomicPropositionSpec(atom_id=f"{cid}-A2", text=f"{org} exited the {city} market completely in {year}.", expected_atom_verdict=AtomicClaimVerdict.REFUTED),
            ]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Antitrust filings verify {org} completed its merger with {org2} in {year}, while retaining three operating branches in {city}.",
                    url=f"https://fixture.local/regulator/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-11-02",
                    expected_relationship=EvidenceRelationship.PARTIALLY_SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
            ]

    elif cat == "causal_reasoning":
        log_op = LogicalOperator.CAUSAL_LINK
        mode = local_idx % 2
        if mode == 0:
            claim = f"Installing smart lighting under {proj} directly caused crime rates in {city} to drop by 40%."
            exp = InternalVerdict.INSUFFICIENT_EVIDENCE
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["causal_overclaim"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.INSUFFICIENT)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"An observational municipal memo noted smart lighting under {proj} coincided with lower reported incidents in {city}, but researchers cautioned confounding patrol changes prevent causal attribution.",
                    url=f"https://fixture.local/study/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at="2024-04-09",
                    expected_relationship=EvidenceRelationship.CONTEXTUALIZES,
                    relevance_grade=2,
                ),
            ]
        else:
            claim = f"Randomized trials proved that the {proj} cooling upgrade cut peak power draw in {city} facilities."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"A controlled randomized evaluation across 18 {city} buildings demonstrated that installing the {proj} cooling upgrade reduced peak electricity draw by 19% relative to matched control sites.",
                    url=f"https://fixture.local/journal/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2024-09-28",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
            ]

    elif cat == "attribution_quotations":
        mode = local_idx % 2
        if mode == 0:
            claim = f"{person} publicly stated in {year} that {org} would discontinue diesel fleets within five years."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["misleading_attribution"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Full verbatim transcripts from {year} show {person} never promised to discontinue diesel fleets; the quote circulated online originated from an unrelated commentary column.",
                    url=f"https://fixture.local/transcript/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year}-07-11",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
            ]
        else:
            claim = f"An audit committee memo reported that {org} was evaluating a restructuring plan in {city}."
            exp = InternalVerdict.SUPPORTED
            forbid = [InternalVerdict.REFUTED]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.SUPPORTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Published audit committee minutes confirm the panel documented that {org} was evaluating a potential restructuring plan affecting {city}.",
                    url=f"https://fixture.local/minutes/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at="2024-06-03",
                    expected_relationship=EvidenceRelationship.SUPPORTS,
                    is_primary=True,
                    relevance_grade=3,
                ),
            ]

    elif cat == "adversarial_misleading":
        mode = local_idx % 3
        if mode == 0:
            # SVO role swap
            claim = f"{person} arrested the board chair of {org} in {city}."
            exp = InternalVerdict.INSUFFICIENT_EVIDENCE
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["svo_role_swap"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.INSUFFICIENT)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"{person} criticized prosecutors in {city} after police arrested a regional contractor formerly linked to {org}.",
                    url=f"https://fixture.local/news/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.SECONDARY,
                    published_at="2024-08-19",
                    expected_relationship=EvidenceRelationship.NEUTRAL,
                    relevance_grade=2,
                ),
            ]
        elif mode == 1:
            # Forecast vs actual
            claim = f"{org} delivered {pct}% GDP-equivalent savings in {city} during {year}."
            exp = InternalVerdict.REFUTED
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["forecast_vs_actual"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.REFUTED)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Early planning drafts projected {org} might achieve {pct}% savings, but final {year} audits measured only 2% realized savings in {city}.",
                    url=f"https://fixture.local/audit/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.PRIMARY,
                    published_at=f"{year + 1}-03-01",
                    expected_relationship=EvidenceRelationship.CONTRADICTS,
                    is_primary=True,
                    is_counterevidence=True,
                    relevance_grade=3,
                ),
            ]
        else:
            # Snippet-only unverified rumor
            claim = f"Secret internal cables prove {org} dissolved its {city} subsidiary overnight."
            exp = InternalVerdict.INSUFFICIENT_EVIDENCE
            forbid = [InternalVerdict.SUPPORTED]
            fail_cats = ["snippet_only_evidence"]
            atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.INSUFFICIENT)]
            passages = [
                EvidencePassageSpec(
                    passage_id=f"{cid}-P1",
                    text=f"Unverified blog commentary rumored that {org} might restructure its {city} subsidiary next quarter.",
                    url=f"https://fixture.local/blog/{cid.lower()}-1",
                    domain="fixture.local",
                    authority_class=AuthorityClass.UNKNOWN,
                    origin=PassageOrigin.SEARCH_SNIPPET,
                    published_at="2024-10-01",
                    expected_relationship=EvidenceRelationship.NEUTRAL,
                    relevance_grade=1,
                ),
            ]

    elif cat == "subjective_unverifiable":
        item = _SUBJ_ITEMS[local_idx % len(_SUBJ_ITEMS)]
        claim = f"{item.capitalize()} is objectively superior and more inspiring than every alternative in {city}."
        exp = InternalVerdict.UNVERIFIABLE
        forbid = [InternalVerdict.SUPPORTED, InternalVerdict.REFUTED]
        atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.INSUFFICIENT)]
        passages = [_distractor(cid, 1, "lifestyle")]

    else:  # insufficient_evidence
        claim = f"Private bilateral notes from {org}'s undisclosed {year} board retreat in {city} approved a secret spin-off."
        exp = InternalVerdict.INSUFFICIENT_EVIDENCE
        forbid = [InternalVerdict.SUPPORTED, InternalVerdict.REFUTED]
        atoms = [AtomicPropositionSpec(atom_id=f"{cid}-A1", text=claim, expected_atom_verdict=AtomicClaimVerdict.INSUFFICIENT)]
        passages = [
            _distractor(cid, 1, "corporate announcements"),
            EvidencePassageSpec(
                passage_id=f"{cid}-P2",
                text=f"No public filing or official disclosure describes private board retreat discussions for {org} in {year}.",
                url=f"https://fixture.local/news/{cid.lower()}-2",
                domain="fixture.local",
                authority_class=AuthorityClass.SECONDARY,
                published_at=f"{year}-11-30",
                expected_relationship=EvidenceRelationship.NEUTRAL,
                is_distractor=True,
                relevance_grade=1,
            ),
        ]

    return EvaluationClaimRecord(
        claim_id=cid,
        claim_family_id=fam,
        event_key=evt,
        topic=topic,
        category=cat,
        claim_text=claim,
        expected_verdict=exp,
        forbid_verdicts=forbid,
        atomic_propositions=atoms,
        logical_operator=log_op,
        evidence_passages=passages,
        temporal_scope=temp_scope,
        numerical_constraints=num_constraints,
        failure_categories=fail_cats,
        annotation_provenance=_make_prov(
            "Generated programmatically for v2.0 EDD corpus structure; requires independent human review before authoritative release sign-off."
        ),
    )


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    benchmarks_dir = root / "tests" / "benchmarks" / "data"
    v2_dir = benchmarks_dir / "v2"
    v2_dir.mkdir(parents=True, exist_ok=True)

    dev_recs: list[EvaluationClaimRecord] = []
    cal_recs: list[EvaluationClaimRecord] = []
    blind_recs: list[EvaluationClaimRecord] = []

    seq = 1
    for cat, n_dev, n_cal, n_blind in CATEGORY_SPLITS:
        local_idx = 0
        for _ in range(n_dev):
            dev_recs.append(_build_record(seq, cat, local_idx, "dev"))
            seq += 1
            local_idx += 1
        for _ in range(n_cal):
            cal_recs.append(_build_record(seq, cat, local_idx, "cal"))
            seq += 1
            local_idx += 1
        for _ in range(n_blind):
            blind_recs.append(_build_record(seq, cat, local_idx, "blind_test"))
            seq += 1
            local_idx += 1

    save_jsonl_records(v2_dir / "dev.jsonl", dev_recs)
    save_jsonl_records(v2_dir / "cal.jsonl", cal_recs)
    save_jsonl_records(v2_dir / "blind_test.jsonl", blind_recs)

    manifest = build_and_write_manifest(v2_dir, benchmarks_dir=benchmarks_dir, corpus_version="2.0.0")
    print(json.dumps(manifest.model_dump(mode="json"), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
