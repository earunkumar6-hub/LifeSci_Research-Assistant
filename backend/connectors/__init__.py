from backend.connectors import crossref, doaj, europe_pmc, openalex, pmc, preprints, pubmed

PROVIDERS = {
    "pubmed": pubmed.search,
    "pmc": pmc.search,
    "europe_pmc": europe_pmc.search,
    "openalex": openalex.search,
    "crossref": crossref.search,
    "doaj": doaj.search,
    "biorxiv": preprints.search_biorxiv,
    "medrxiv": preprints.search_medrxiv,
}

DEFAULT_PROVIDERS = ["pubmed", "pmc", "europe_pmc", "openalex"]
