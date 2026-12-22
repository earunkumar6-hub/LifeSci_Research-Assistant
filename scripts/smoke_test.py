"""End-to-end smoke test against a running backend.

Usage:  python scripts/smoke_test.py --token <API_TOKEN> [--pdf path/to/open_access_paper.pdf] [--keep]
Runs the full workflow (search -> upload -> analyze -> similarity -> matrix -> gaps -> questions -> review ->
citation verification -> exports -> usage) and deletes the test project at the end unless --keep is given.
"""
import argparse
import sys
import time

import httpx

TOPIC = "Biodegradable polymeric nanoparticles for cancer therapy"
EXPORTS = ["literature_review.md", "literature_review.docx", "literature_review.pdf", "references.json",
           "evidence_matrix.csv", "research_gaps.json", "paper_analysis.json", "bundle.zip"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--token", required=True)
    ap.add_argument("--pdf")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    c = httpx.Client(base_url=a.base, headers={"Authorization": f"Bearer {a.token}"}, timeout=600)
    failures = []

    def step(name, fn):
        t = time.time()
        try:
            out = fn()
            print(f"[ OK ] {name} ({time.time() - t:.1f}s)")
            return out
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] {name}: {e}")
            failures.append(name)
            return None

    def ok(r):
        r.raise_for_status()
        return r

    health = step("health", lambda: ok(c.get("/api/health")).json())
    if health:
        print(f"       llm_enabled={health['llm_enabled']} embedding_mode={health['embedding_mode']}")
    step("auth rejects missing token", lambda: httpx.get(f"{a.base}/api/projects").status_code == 401 or (_ for _ in ()).throw(AssertionError("not 401")))
    proj = step("create project", lambda: ok(c.post("/api/projects", json={"name": "Smoke test", "research_topic": TOPIC})).json())
    if not proj:
        return 1
    pid = proj["id"]

    def search():
        d = ok(c.post(f"/api/projects/{pid}/search", json={"year_from": 2015, "max_results": 30})).json()
        assert d["papers"], "no papers returned"
        print(f"       raw={d['meta']['raw_count']} dedup={d['meta']['deduplicated_count']} kept={len(d['papers'])} errors={len(d['meta']['errors'])}")
        return d
    step("literature search", search)

    upload_id = None
    if a.pdf:
        def upload():
            with open(a.pdf, "rb") as f:
                d = ok(c.post("/api/papers/upload", data={"project_id": pid}, files={"file": ("paper.pdf", f, "application/pdf")})).json()
            print(f"       title={d['title'][:70]!r} sections={d['sections_detected']}")
            return d["id"]
        upload_id = step("upload PDF", upload)
        step("reject non-PDF", lambda: c.post("/api/papers/upload", data={"project_id": pid},
                                              files={"file": ("x.pdf", b"not a pdf", "application/pdf")}).status_code == 415
             or (_ for _ in ()).throw(AssertionError("expected 415")))
    if upload_id:
        step("analyze paper", lambda: ok(c.post(f"/api/papers/{upload_id}/analyze")).json()["analysis"]["extraction_method"])

        def sim():
            d = ok(c.post(f"/api/papers/{upload_id}/similarity", json={"top_k": 5})).json()
            assert d["results"], "no similar papers"
            print(f"       top={d['results'][0]['similarity_score']} ({d['results'][0]['similarity_type']}) {d['results'][0]['title'][:60]!r}")
        step("similarity", sim)

    def matrix():
        d = ok(c.post(f"/api/projects/{pid}/evidence-matrix", json={"limit": 20})).json()
        print(f"       rows={len(d['rows'])} themes={len(d['themes'])} contradictions={len(d['contradictions'])} stats={d['stats']}")
    step("evidence matrix", matrix)

    def gaps():
        d = ok(c.post(f"/api/projects/{pid}/research-gaps", json={})).json()
        assert d["gaps"], "no gaps"
        print(f"       method={d['method']} gaps={len(d['gaps'])}")
    step("research gaps", gaps)
    step("research questions", lambda: len(ok(c.post(f"/api/projects/{pid}/research-questions", json={"framework": "PICO"})).json()))

    def review():
        d = ok(c.post(f"/api/projects/{pid}/literature-review", json={"desired_length": "short", "citation_style": "Vancouver"})).json()
        print(f"       method={d['generation_method']} sources={d['source_count']} issues={len(d['methodology']['guardrail_issues'])}")
        return d["id"]
    rid = step("literature review", review)
    if rid:
        def verify():
            d = ok(c.post("/api/citations/verify", json={"review_id": rid})).json()
            print(f"       overall={d['overall_status']} counts={d['counts']}")
        step("citation verification", verify)
    for f in EXPORTS:
        step(f"export {f}", lambda f=f: len(ok(c.get(f"/api/projects/{pid}/export", params={"file": f})).content) > 100
             or (_ for _ in ()).throw(AssertionError("empty export")))
    step("usage summary", lambda: ok(c.get("/api/usage")).json())
    step("usage budget", lambda: ok(c.get("/api/usage/budget")).json())
    step("dashboard", lambda: ok(c.get("/api/dashboard")).json())
    if not a.keep:
        step("delete project", lambda: ok(c.delete(f"/api/projects/{pid}")))
    print(f"\n{'ALL PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
