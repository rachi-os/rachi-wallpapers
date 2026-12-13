"""Command line of `wall`."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, addentry, bulkadd, crawl, library, net, publish, pull, rejected, review, sets, store, stores, verify
from .errors import EXIT_NETWORK, EXIT_NOT_FOUND, EXIT_OK, EXIT_USAGE, WallError
from .fetch import Fetcher, Query, check_size

ROOT = Path(__file__).resolve().parents[2]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _UsageExit(message)


class _UsageExit(Exception):
    pass


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output")
    store_option = argparse.ArgumentParser(add_help=False)
    store_option.add_argument("--store", help="storage repository of wall.toml (default: public)")
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument("--slow", action="store_true", help="double every request interval")
    network.add_argument("--max-downloads", type=int, default=None, help="images downloaded per run (default from wall.toml, 200)")

    parser = Parser(prog="wall", description="Tooling of the rachi-wallpapers repository (v%s)." % __version__)
    sub = parser.add_subparsers(dest="command", parser_class=Parser, required=True)

    fetch = sub.add_parser("fetch", parents=[common, network], help="download the image behind each URL into local/")
    fetch.add_argument("urls", nargs="+")
    fetch.add_argument("--force", action="store_true", help="fetch again and skip duplicate checks")

    search = sub.add_parser("search", parents=[common, network], help="search a source and fetch the results")
    source = search.add_subparsers(dest="source", parser_class=Parser, required=True)
    wallhaven = source.add_parser("wallhaven", parents=[common, network])
    wallhaven.add_argument("query")
    wallhaven.add_argument("--atleast")
    wallhaven.add_argument("--ratios")
    wallhaven.add_argument("--sorting", default="toplist", choices=["toplist", "relevance", "random", "date_added", "views", "favorites"])
    wallhaven.add_argument("--limit", type=int, default=10)
    wallhaven.add_argument("--anime", action="store_true", help="include the anime category")
    wallhaven.add_argument("--no-general", action="store_true", help="leave out the general category")
    pexels = source.add_parser("pexels", parents=[common, network])
    pexels.add_argument("query")
    pexels.add_argument("--limit", type=int, default=10)

    sub.add_parser("review", parents=[common], help="write local/review.html")
    sub.add_parser("list", parents=[common], help="list the inbox entries")

    reject = sub.add_parser("reject", parents=[common], help="move inbox entries to local/rejected; pull never brings them back")
    reject.add_argument("names", nargs="*", help="readable inbox names (see `wall list`)")
    reject.add_argument("--from-file", help="a file with one name per line (first tab-separated column; blank and # lines ignored)")
    reject.add_argument("--reason", default="", help="why, kept in local/rejected.json")
    reject.add_argument("--dry-run", action="store_true", help="show what would be rejected, change nothing")

    add = sub.add_parser("add", parents=[common, store_option], help="add an inbox entry to the store's sources file")
    add.add_argument("slug", nargs="?")
    add.add_argument("--genre", help="required for one entry; --all-inbox takes each entry's own genre")
    add.add_argument("--all-inbox", action="store_true", help="add every inbox entry not in any store yet")
    add.add_argument("--pick", type=int, metavar="N", help="with --all-inbox: only N entries")
    add.add_argument("--spread", choices=["genres"], help="with --pick: round robin across genres in `wall list` order")
    add.add_argument("--dry-run", action="store_true", help="with --all-inbox: print the picked names, write nothing")
    add.add_argument("--owner-exception", metavar="DATE", help="YYYY-MM-DD: unknown licence kept as an owner exception")
    add.add_argument("--licence", help='SPDX id, or "Pexels-License"')
    add.add_argument("--permission-date", help="YYYY-MM-DD, when the author allowed it")
    add.add_argument("--author")
    add.add_argument("--base", action="store_true")
    add.add_argument("--id", dest="image_id")
    add.add_argument("--title")

    pull_parser = sub.add_parser("pull", parents=[common, network], help="run the searches of queries.toml")
    pull_parser.add_argument("--genre")
    pull_parser.add_argument("--source")
    pull_parser.add_argument("--dry-run", action="store_true")
    pull_parser.add_argument("--limit", type=int, help="cap every query's limit")
    pull_parser.add_argument("--again", action="store_true", help="repeat queries finished in an earlier run")
    pull_parser.add_argument("--queries", default=str(ROOT / "queries.toml"))

    crawl_parser = sub.add_parser("crawl", parents=[common, network], help="fetch wallpaper pages from a category page")
    crawl_source = crawl_parser.add_subparsers(dest="source", parser_class=Parser, required=True)
    zastavok = crawl_source.add_parser("zastavok", parents=[common, network])
    zastavok.add_argument("url")
    zastavok.add_argument("--limit", type=int, default=10)
    zastavok.add_argument("--atleast")

    set_parser = sub.add_parser("set", parents=[common, store_option], help="sets of images by id and sha256")
    set_sub = set_parser.add_subparsers(dest="set_command", parser_class=Parser, required=True)
    set_build = set_sub.add_parser("build", parents=[common, store_option])
    set_build.add_argument("name")

    gc = sub.add_parser("gc", parents=[common], help="delete objects no entry and no set refers to")
    gc.add_argument("--dry-run", action="store_true")
    sub.add_parser("library", parents=[common], help="rebuild local/library (hard links, by genre and readable name)")
    rename = sub.add_parser("rename", parents=[common], help="give an entry another readable name")
    rename.add_argument("name")
    rename.add_argument("new_name")
    publish_parser = sub.add_parser("publish", parents=[common, store_option], help="upload the sources.toml objects to the objects-<hex> releases (write access)")
    publish_parser.add_argument("--dry-run", action="store_true", help="print the plan, upload nothing")
    verify_parser = sub.add_parser("verify", parents=[common, network, store_option], help="read-only checks for CI: --licences, --releases, --sample N (exit 0 ok, 1 mismatch or forbidden, 2 bad input, 4 source unreachable)")
    verify_parser.add_argument("--licences", action="store_true", help="every entry has an allowed licence and its credit")
    verify_parser.add_argument("--releases", action="store_true", help="sources.toml sha256 against the release assets' digest (no download)")
    verify_parser.add_argument("--sample", type=int, metavar="N", help="download N random entries from their source and compare sha256")
    verify_parser.add_argument("--seed", type=int, help="seed of the random sample")
    sub.add_parser("migrate-store", parents=[common], help="move image files of old inbox folders into local/objects")
    return parser


def make_fetcher(args, root):
    config = net.load_config(root)
    cap = args.max_downloads if args.max_downloads is not None else config["max_downloads"]
    throttle = net.Throttle(config, slow=args.slow)
    quota_file = Path(root) / "local" / "quota.json"
    quota_file.parent.mkdir(parents=True, exist_ok=True)
    fetcher = Fetcher(root, net.Http(throttle, max_downloads=cap, quota_file=str(quota_file)))
    if not args.json:
        fetcher.log = lambda text: print(text, file=sys.stderr)
    return fetcher


def emit(args, data, text):
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(text)


def refresh_library(root, fetcher):
    """Rebuild the library at the end of a download command; warnings join the run's notes."""
    result = library.rebuild(root)
    fetcher.http.throttle.notes.extend(f"warning: {text}" for text in result["warnings"])
    return result


def results_code(results):
    codes = [item.get("code", EXIT_NETWORK) for item in results if item.get("status") == "failed"]
    return max(codes, default=EXIT_OK)


def format_result(item):
    label = item.get("name") or item.get("slug") or item.get("url") or item.get("id", "?")
    detail = item.get("reason") or item.get("error") or ""
    return f"{item['status']:8} {label}  {detail}".rstrip()


def run(args, root=ROOT, log=lambda text: print(text, file=sys.stderr)):
    command = args.command
    if command == "fetch":
        fetcher = make_fetcher(args, root)
        results = []
        for url in args.urls:
            results.append(fetcher.fetch_url(url, force=args.force))
            if fetcher.http.cap_reached:
                break
        refresh_library(root, fetcher)
        emit(args, {"results": results, "notes": fetcher.http.throttle.notes}, "\n".join(format_result(item) for item in results + [{"status": "note", "slug": note} for note in fetcher.http.throttle.notes]))
        return results_code(results)
    if command == "search":
        fetcher = make_fetcher(args, root)
        if args.source == "wallhaven":
            query = Query("wallhaven", args.query, atleast=args.atleast, ratios=args.ratios, sorting=args.sorting, limit=args.limit, anime=args.anime, general=not args.no_general)
            if args.atleast:
                check_size(args.atleast)
        else:
            query = Query("pexels", args.query, limit=args.limit)
        results = []
        for index, candidate in enumerate(fetcher.candidates(query)):
            if index >= args.limit or fetcher.http.cap_reached:
                break
            known = fetcher.lookup(candidate.key)
            if known and known[0] in ("entry", "skipped"):
                results.append({"slug": candidate.slug, "source": candidate.source, "status": "skipped", "reason": "already known"})
                continue
            if fetcher.is_rejected(candidate.source, candidate.slug):
                results.append({"slug": candidate.slug, "source": candidate.source, "status": "skipped", "reason": "rejected"})
                continue
            try:
                item = candidate.resolve()
            except WallError as error:
                results.append({"slug": candidate.slug, "status": "failed", "error": error.message, "code": error.code})
                continue
            results.append(fetcher.fetch_item(item, min_size=check_size(args.atleast) if args.atleast else None))
        refresh_library(root, fetcher)
        emit(args, {"results": results, "notes": fetcher.http.throttle.notes}, "\n".join(format_result(item) for item in results))
        return results_code(results)
    if command == "review":
        target, count = review.build(root)
        emit(args, {"path": str(target), "images": count}, f"wrote {target} ({count} images)")
        return EXIT_OK
    if command == "list":
        entries = store.list_entries(root)
        rows = [
            {key: entry.get(key) for key in ("source", "name", "slug", "title", "author", "licence", "width", "height", "sha256")}
            for entry in entries
        ]
        emit(args, {"entries": rows}, "\n".join(f"{row['source']}/{row['name']}  {row['width']}x{row['height']}  {row['licence']}  {row['title']}" for row in rows) or "the inbox is empty")
        return EXIT_OK
    if command == "reject":
        names = list(args.names)
        if args.from_file:
            names += rejected.read_names(args.from_file)
        if not names:
            raise addentry.UsageError("reject needs at least one name or --from-file")
        result = rejected.reject(root, names, args.reason, args.dry_run)
        verb = "would reject" if args.dry_run else "rejected"
        lines = [f"{verb} {len(result['rejected'])}: " + ", ".join(result["rejected"])] if result["rejected"] else [f"{verb} nothing"]
        lines += [f"unknown, skipped: {name}" for name in result["unknown"]]
        emit(args, result, "\n".join(lines))
        return EXIT_OK
    if command == "add":
        chosen = stores.get_store(root, args.store)
        if args.all_inbox:
            if args.slug or args.genre:
                raise addentry.UsageError("--all-inbox takes no slug and no --genre")
            summary = bulkadd.add_all(root, chosen, args.licence, args.owner_exception, args.pick, args.spread, args.dry_run)
            emit(args, summary, bulkadd.format_summary(summary))
            return EXIT_OK
        if not args.slug or not args.genre:
            raise addentry.UsageError("add needs a slug and --genre (or --all-inbox)")
        result = addentry.add(root, args.slug, args.genre, args.licence, args.permission_date, args.author, args.base, args.image_id, args.title, chosen, args.owner_exception)
        emit(args, result, f"added {result['id']} to store {result['store']}\n{result['entry']}")
        return EXIT_OK
    if command == "pull":
        queries = pull.load_queries(args.queries)
        if args.genre:
            queries = [query for query in queries if query.genre == args.genre]
        if args.source:
            queries = [query for query in queries if query.source == args.source]
        if not queries:
            raise addentry.UsageError("no query matches --genre/--source")
        fetcher = make_fetcher(args, root)
        summary = pull.run(queries, fetcher, root, dry_run=args.dry_run, limit_cap=args.limit, again=args.again, log=(lambda text: None) if args.json else log)
        summary["notes"] += fetcher.http.throttle.notes
        if not args.dry_run:
            refresh_library(root, fetcher)
            summary["notes"] += [note for note in fetcher.http.throttle.notes if note not in summary["notes"]]
            summary["review"] = str(review.build(root)[0])
        lines = []
        totals = {"new": 0, "failed": 0}
        for genre, bucket in summary["genres"].items():
            lines.append(f"{genre}: new {len(bucket['new'])}, skipped {len(bucket['skipped'])}, failed {len(bucket['failed'])}")
            totals["new"] += len(bucket["new"])
            totals["failed"] += len(bucket["failed"])
            lines += [f"  failed {item['id']}: {item['error']}" for item in bucket["failed"]]
        lines += [f"note: {note}" for note in summary["notes"]]
        if "review" in summary:
            lines.append(f"review: {summary['review']}")
        emit(args, summary, "\n".join(lines))
        return EXIT_NETWORK if totals["failed"] and not totals["new"] else EXIT_OK
    if command == "crawl":
        fetcher = make_fetcher(args, root)
        atleast = check_size(args.atleast) if args.atleast else None
        results = crawl.crawl_zastavok(fetcher, args.url, args.limit, atleast)
        refresh_library(root, fetcher)
        emit(args, {"results": results, "notes": fetcher.http.throttle.notes}, "\n".join(format_result(item) for item in results))
        return results_code(results)
    if command == "set":
        result = sets.build_set(root, args.name, stores.get_store(root, args.store).sources)
        emit(args, result, f"wrote {result['path']}: {result['images']} images, {result['present']} present locally; nothing copied")
        return EXIT_OK
    if command == "gc":
        result = sets.gc(root, args.dry_run)
        verb = "would delete" if args.dry_run else "deleted"
        emit(args, result, f"{verb} {len(result['objects'])} unreferenced objects ({result['bytes'] / 1048576:.1f} MB)\n" + "\n".join(result["objects"]))
        return EXIT_OK
    if command == "library":
        result = library.rebuild(root)
        text = f"{result['files']} files in {result['path']} ({result['linked']} linked, {result['removed']} removed)"
        emit(args, result, "\n".join([text, *[f"warning: {warning}" for warning in result["warnings"]]]))
        return EXIT_OK
    if command == "rename":
        result = sets.rename(root, args.name, args.new_name)
        emit(args, result, f"renamed {result['old']} to {result['new']}")
        return EXIT_OK
    if command == "publish":
        chosen = stores.get_store(root, args.store)
        summary = publish.publish(root, dry_run=args.dry_run, sources=chosen.sources, repo=chosen.repo)
        emit(args, summary, publish.format_summary(summary))
        return EXIT_OK
    if command == "verify":
        hasher = None
        if args.sample:
            fetcher = make_fetcher(args, root)
            hasher = lambda source: verify.download_sha256(fetcher, source)  # noqa: E731
        chosen = stores.get_store(root, args.store)
        publisher = publish.Publisher(throttle=net.Throttle(net.load_config(root), slow=args.slow), repo=chosen.repo) if args.releases else None
        report = verify.run(root, args.licences, args.releases, args.sample, args.seed, publisher, hasher, chosen)
        emit(args, report, verify.format_report(report))
        return verify.exit_code(report)
    if command == "migrate-store":
        result = sets.migrate_store(root)
        emit(args, result, f"migrated {result['migrated']} entries into local/objects, named {result['named']}")
        return EXIT_OK
    raise addentry.UsageError(f"unknown command {command}")


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageExit as error:
        print(f"wall: {error}", file=sys.stderr)
        return EXIT_USAGE
    except SystemExit as error:
        return error.code or EXIT_OK
    try:
        return run(args)
    except WallError as error:
        if getattr(args, "json", False):
            print(json.dumps({"error": error.message, "code": error.code}, ensure_ascii=False))
        else:
            print(f"wall: {error.message}", file=sys.stderr)
        return error.code
    except KeyboardInterrupt:
        print("wall: interrupted; progress is kept in local/", file=sys.stderr)
        return 130
