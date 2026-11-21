from pathlib import Path

import yaml
import sys

def parse_only(args, order, graph):
    keep = {p.strip() for p in args.only.split(",") if p.strip()}
    by_name = {Path(p.dir).name: p.dir for p in order}
    selected: set[str] = set()

    def add(dirname: str) -> None:
        if dirname in selected:
            return
        for dep in graph.in_repo_deps.get(dirname, set()):
            add(dep)
        selected.add(dirname)

    for k in keep:
        target = by_name.get(k)
        if target is None:
            print(f"warning: --only '{k}' matches no package dir", file=sys.stderr)
            continue
        add(target)
    order = [p for p in order if p.dir in selected]
    print(f"[plan] restricted to --only {sorted(keep)} "
          f"(incl. in-repo deps): {len(order)} package(s)")
    return order


def get_always_to_build(args, order) -> tuple[set[str], set[str], bool]:
    cfg = Path(args.config)
    if not cfg.exists():
        print(f"[config] config file not found ({cfg}); building all")
        return order, set(), True

    try:
        data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        print(f"warning: failed to parse config {cfg}: {e}; building all", file=sys.stderr)
        return order, set(), True

    always = {str(x).strip() for x in (data.get("always-build") or [])}
    print(f"[config] always-build ({len(always)}): "
          f"{', '.join(sorted(always))}")
    return order, always, False


def get_needs_built(order, always, remote) -> set[str]:
    selected: set[str] = set()
    for p in order:
        if any(n in always for n in p.names):
            selected.add(p.dir)
            print(f"  keep {p.primary_name} (always-build)")
            continue
        missing = [n for n in p.names if p.version not in remote.get(n, set())]
        if missing:
            selected.add(p.dir)
            print(f"  keep {p.primary_name} (Gitea lacks v{p.version} "
                  f"for: {', '.join(missing)})")
        else:
            print(f"  skip {p.primary_name} (already at v{p.version} in Gitea)")
    return selected


def get_nested_deps(selected, graph) -> set[str]:
    expanded: set[str] = set(selected)
    worklist = list(expanded)
    while worklist:
        d = worklist.pop()
        for dep in graph.in_repo_deps.get(d, set()):
            if dep not in expanded:
                expanded.add(dep)
                worklist.append(dep)
                print(f"  keep {Path(dep).name} (dep of {Path(d).name})")
    return expanded


def parse_config(args, order, graph, remote):
    order, always, build_all = get_always_to_build(args, order)
    if build_all:
        return always
    selected = get_needs_built(order, always, remote)
    expanded = get_nested_deps(selected, graph)
    order = [p for p in order if p.dir in expanded]
    print(f"[plan] restricted by config: {len(order)} package(s)")
    return order
