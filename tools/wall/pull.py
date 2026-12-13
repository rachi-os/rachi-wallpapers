"""wall pull: run queries.toml, resumable, one failure never stops the rest."""

import tomllib
from datetime import datetime, timezone

from . import store
from .errors import NetworkError, NotFoundError, UsageError
from .fetch import Query, check_size

MAX_EXAMINED_FACTOR = 8


def load_queries(path):
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError as error:
        raise NotFoundError(f"{path} not found") from error
    except tomllib.TOMLDecodeError as error:
        raise UsageError(f"{path}: {error}") from error
    queries = []
    for raw in data.get("crawl", []):
        for field in ("genre", "url"):
            if field not in raw:
                raise UsageError(f"{path}: a [[crawl]] lacks `{field}`")
        queries.append(Query(source="zastavok", q=raw["url"], genre=raw["genre"], atleast=raw.get("atleast"), limit=int(raw.get("limit", 10))))
    for raw in data.get("query", []):
        for field in ("genre", "source", "q"):
            if field not in raw:
                raise UsageError(f"{path}: a [[query]] lacks `{field}`")
        queries.append(
            Query(
                source=raw["source"],
                q=raw["q"],
                genre=raw["genre"],
                atleast=raw.get("atleast"),
                ratios=raw.get("ratios"),
                sorting=raw.get("sorting", "toplist"),
                limit=int(raw.get("limit", 10)),
                anime=bool(raw.get("anime", False)),
                general=bool(raw.get("general", True)),
                ai_art=bool(raw.get("ai_art", False)),
            )
        )
    return queries


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _empty():
    return {"new": [], "skipped": [], "failed": []}


def run(queries, fetcher, root, dry_run=False, limit_cap=None, again=False, log=lambda text: None):
    state_path = store.local_dir(root) / "state.json"
    state = store.read_json(state_path, {}) or {}
    state.setdefault("queries", {})
    if again:
        state["queries"] = {}
    genres, notes, planned = {}, [], set()
    fetcher.log = log
    for query in queries:
        bucket = genres.setdefault(query.genre, _empty())
        limit = min(query.limit, limit_cap) if limit_cap else query.limit
        if state["queries"].get(query.key, {}).get("done") and not dry_run:
            notes.append(f"{query.key}: finished in an earlier run (use --again to repeat)")
            continue
        log(f"query {query.key} (limit {limit})")
        examined, found = 0, 0
        try:
            for candidate in fetcher.candidates(query):
                if found >= limit or examined >= limit * MAX_EXAMINED_FACTOR:
                    break
                examined += 1
                name = f"{candidate.source}/{candidate.slug}"
                known = fetcher.lookup(candidate.key)
                if known and known[0] in ("entry", "skipped"):
                    bucket["skipped"].append({"id": name, "reason": "already known"})
                    continue
                if fetcher.is_rejected(candidate.source, candidate.slug):
                    bucket["skipped"].append({"id": name, "reason": "rejected"})
                    continue
                if dry_run:
                    if candidate.key in planned:
                        bucket["skipped"].append({"id": name, "reason": "already planned by another query"})
                        continue
                    planned.add(candidate.key)
                    found += 1
                    bucket["new"].append({"id": name, "reason": "would fetch"})
                    continue
                try:
                    result = fetcher.fetch_item(candidate.resolve(), genre=query.genre or None, min_size=check_size(query.atleast) if query.atleast else None)
                except (NotFoundError, NetworkError) as error:
                    result = {"status": "failed", "error": error.message, "code": error.code}
                result["id"] = name
                bucket[result["status"]].append(result)
                failed = state.setdefault("failed", {})
                if result["status"] == "failed":
                    failed[name] = {"error": result["error"], "at": _now()}
                else:
                    failed.pop(name, None)
                if not dry_run:
                    store.write_json_atomic(state_path, state)
                if result["status"] == "new":
                    found += 1
                if fetcher.http.cap_reached:
                    notes.append(f"stopped: the cap of {fetcher.http.max_downloads} downloads per run is reached")
                    return {"genres": genres, "notes": notes}
                log(f"  {name}: {result['status']} {result.get('reason') or result.get('error') or ''}".rstrip())
        except (NotFoundError, NetworkError, UsageError) as error:
            if query.source == "pexels" and "PEXELS_API_KEY" in error.message:
                notes.append(f"{query.key}: skipped, PEXELS_API_KEY is not set")
                continue
            bucket["failed"].append({"id": query.key, "error": error.message, "code": error.code})
            log(f"  query failed: {error.message}")
            continue
        if not dry_run:
            state["queries"][query.key] = {"done": True, "at": _now()}
            store.write_json_atomic(state_path, state)
    return {"genres": genres, "notes": notes}
