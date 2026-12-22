import re
from collections import Counter

STOPWORDS = set("""a an and are as at be been being but by can could did do does for from had has have how in into is it its
of on or our over such than that the their them then there these they this those through to under up was we were what when
where which while who why will with within without would using used use based between among via versus vs study studies
paper review analysis results result effect effects new novel potential role roles also may however both each more most
other some than well after before during high low significantly significant compared showed show shown found""".split())
# Generic academic vocabulary: excluded from keyword/theme labels, kept out of STOPWORDS so matching still sees them
GENERIC = set("""promising recent recently strategies strategy types type utilizing utilize synthetically approaches approach
development developed advances advance applications application current various including provide provides present presents
potential therapeutic overview perspectives perspective challenges challenge future however moreover furthermore thus
properties property based design designed improved improve article discuss discussed highlight highlights focus focuses
emerging novel review reviews system systems field fields great number several different major main key
manner further toward towards within across able achieve achieved often still many due thereby whereas obtained
overall particular specific year years related respectively widely strong safe effective efficient enable enables enabling""".split())

# Small curated vocabularies used by heuristic extraction when no LLM is available.
STUDY_DESIGNS = [
    ("meta-analysis", r"meta-analys"), ("systematic review", r"systematic review"),
    ("randomized controlled trial", r"randomi[sz]ed (controlled |clinical )?trial|\bRCT\b"),
    ("clinical trial", r"clinical trial|phase (i|ii|iii|1|2|3)\b"), ("cohort study", r"cohort"),
    ("case-control study", r"case[- ]control"), ("cross-sectional study", r"cross[- ]sectional"),
    ("case report", r"case report"), ("narrative review", r"\breview\b"),
    ("in vivo study", r"in vivo|mice|murine|\brats?\b|xenograft|zebrafish"),
    ("in vitro study", r"in vitro|cell line|cultured cells"), ("computational study", r"in silico|molecular dynamics|docking|simulation"),
]
ORGANISMS = ["mice", "mouse", "murine", "rat", "rats", "zebrafish", "rabbit", "pig", "porcine", "primate", "dog", "canine",
             "drosophila", "c. elegans", "yeast", "e. coli", "human", "patients", "volunteers"]
CELL_LINE_RE = re.compile(r"\b(HeLa|MCF-?7|MDA-MB-\d+|A549|HepG2|HEK-?293T?|U87(?:MG)?|PC-?3|LNCaP|HCT-?116|SW480|4T1|B16(?:-?F10)?|"
                          r"CT26|Caco-2|Jurkat|THP-1|RAW\s?264\.7|SK-OV-3|HT-?29|Panc-1|U2OS|NIH-?3T3|L929|HUVEC)\b", re.I)
METHOD_TERMS = ["flow cytometry", "western blot", "pcr", "qpcr", "rt-pcr", "elisa", "mtt assay", "cck-8", "confocal microscopy",
                "transmission electron microscopy", "tem", "sem", "dynamic light scattering", "dls", "zeta potential", "hplc",
                "mass spectrometry", "rna-seq", "single-cell", "immunohistochemistry", "histology", "fluorescence imaging",
                "mri", "pet", "ct imaging", "xenograft", "tumor volume", "survival analysis", "kaplan-meier", "cox regression",
                "logistic regression", "machine learning", "deep learning", "molecular docking", "nanoprecipitation",
                "emulsion", "encapsulation efficiency", "drug release", "cytotoxicity", "apoptosis assay", "biodistribution",
                "pharmacokinetics", "crispr", "sequencing", "proteomics", "metabolomics", "microarray", "questionnaire",
                "interview", "randomization", "placebo"]
POPULATION_TERMS = ["children", "pediatric", "paediatric", "adolescents", "adults", "elderly", "older adults", "women", "men",
                    "pregnant", "neonates", "infants", "postmenopausal", "healthy volunteers", "patients"]
COUNTRIES = ["USA", "United States", "China", "India", "Japan", "Germany", "United Kingdom", "UK", "France", "Italy", "Spain",
             "Canada", "Australia", "Brazil", "Korea", "Iran", "Netherlands", "Switzerland", "Sweden", "Singapore", "Egypt",
             "Saudi Arabia", "Turkey", "Mexico", "South Africa", "Nigeria", "Pakistan", "Israel", "Denmark", "Belgium",
             "Portugal", "Poland", "Taiwan", "Malaysia", "Thailand", "Vietnam", "Bangladesh", "Kenya", "Ethiopia", "Chile",
             "Argentina", "Colombia", "Norway", "Finland", "Austria", "Ireland", "Greece", "Czech Republic", "Russia", "Indonesia"]
SYNONYMS = {
    "cancer": ["tumor", "neoplasm", "carcinoma", "oncology", "malignancy"],
    "tumor": ["cancer", "neoplasm", "tumour"],
    "nanoparticles": ["nanocarriers", "nanomedicine", "nanoformulation"],
    "nanoparticle": ["nanocarrier", "nanomedicine"],
    "biodegradable": ["bioresorbable", "degradable"],
    "polymeric": ["polymer-based", "PLGA", "polylactic"],
    "therapy": ["treatment", "therapeutics"],
    "treatment": ["therapy", "management"],
    "drug delivery": ["drug carrier", "targeted delivery"],
    "diabetes": ["diabetes mellitus", "hyperglycemia"],
    "inflammation": ["inflammatory response"],
    "antibiotic": ["antimicrobial", "antibacterial"],
    "vaccine": ["immunization", "vaccination"],
    "alzheimer": ["dementia", "neurodegeneration"],
    "obesity": ["overweight", "adiposity"],
    "hypertension": ["high blood pressure"],
    "gene therapy": ["gene delivery", "genetic therapy"],
}


def tokens(text: str | None) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9\-]+", (text or "").lower()) if t not in STOPWORDS and len(t) > 2]


def keywords(text: str, n: int = 10) -> list[str]:
    return [w for w, _ in Counter(t for t in tokens(text) if t not in GENERIC).most_common(n)]


def normalize_title(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def sentences(text: str | None) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", re.sub(r"\s+", " ", text or "").strip())
    return [p.strip() for p in parts if len(p.strip()) > 20]


def find_terms(text: str | None, terms: list[str]) -> list[str]:
    low = (text or "").lower()
    # (?!['’]s) skips institution names such as "Children's Hospital"
    return [t for t in terms if re.search(rf"(?<![a-z]){re.escape(t.lower())}(?![a-z])(?!['’]s)", low)]


def study_design(text: str | None) -> str | None:
    for label, pattern in STUDY_DESIGNS:
        if re.search(pattern, text or "", re.I):
            return label
    return None


def overlap(a: str | None, b: str | None) -> float:
    ta, tb = set(tokens(a)), set(tokens(b))
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def best_supporting_sentence(claim: str, text: str | None) -> tuple[str | None, float]:
    """Find the source sentence that best supports a claim, so every claim is traceable to verbatim text."""
    best, score = None, 0.0
    for s in sentences(text):
        o = overlap(claim, s)
        if o > score:
            best, score = s, o
    return best, round(score, 3)
