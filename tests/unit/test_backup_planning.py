"""Pure mapping contract: no archive, database, runtime or filesystem access."""

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from atc.backup.planning import (
    ContextReference,
    MappingInventory,
    ProjectDecision,
    ProjectReference,
    RootMapping,
    plan_paths,
)


def inventory(*projects, contexts=()):
    return MappingInventory(projects=projects, contexts=contexts, complete=True)


def test_every_project_requires_exactly_one_explicit_decision():
    data = inventory(ProjectReference("p", "/old/p"), ProjectReference("empty", None))
    with pytest.raises(ValueError, match="every project"):
        plan_paths(data, (ProjectDecision("p", "map", "/new/p"),), ("/new",))
    result = plan_paths(
        data, (ProjectDecision("p", "map", "/new/p"), ProjectDecision("empty", "detach")), ("/new",)
    )
    assert [p.action for p in result.projects] == ["map", "detach"]
    assert result.activation_allowed is False
    assert result.database_action == "preserve_whole_database_and_history_unchanged"
    json.dumps(asdict(result))


@pytest.mark.parametrize(
    "decisions",
    [
        (ProjectDecision("p", "detach"), ProjectDecision("p", "detach")),
        (ProjectDecision("other", "detach"),),
        (ProjectDecision("p", "map"),),
        (ProjectDecision("p", "detach", "/new/p"),),
        (ProjectDecision("p", "oops"),),
    ],
)
def test_invalid_decisions(decisions):
    with pytest.raises(ValueError):
        plan_paths(inventory(ProjectReference("p", "/old/p")), decisions, ("/new",))


@pytest.mark.parametrize(
    "target",
    ["/outside/p", "/newish/p", "/new/../escape", "relative", "//new/p", "/new/p/", "/new/p\\x"],
)
def test_destination_must_be_canonical_and_within_chosen_root(target):
    with pytest.raises(ValueError):
        plan_paths(
            inventory(ProjectReference("p", "/old/p")),
            (ProjectDecision("p", "map", target),),
            ("/new",),
        )


@pytest.mark.parametrize(
    "targets",
    [
        ("/new/a", "/new/a"),
        ("/new/a", "/new/a/sub"),
        ("/new/A", "/new/a"),
        ("/new/é", "/new/e\u0301"),
    ],
)
def test_project_destination_collisions(targets):
    with pytest.raises(ValueError, match="collision"):
        plan_paths(
            inventory(ProjectReference("a", "/old/a"), ProjectReference("b", "/old/b")),
            tuple(ProjectDecision(p, "map", t) for p, t in zip(("a", "b"), targets, strict=True)),
            ("/new",),
        )


@pytest.mark.parametrize(
    "rules",
    [
        (RootMapping("/old", "/new"), RootMapping("/old/p", "/other")),
        (RootMapping("/old", "/new"), RootMapping("/else", "/new/sub")),
        (RootMapping("/OLD", "/new"), RootMapping("/old", "/other")),
    ],
)
def test_ambiguous_root_mappings_rejected(rules):
    with pytest.raises(ValueError, match="collision"):
        plan_paths(inventory(), (), ("/new", "/other"), rules)


def test_scoped_global_and_session_context_review_without_replacing_history(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("filesystem probe")

    for name in ("stat", "exists", "resolve", "open"):
        monkeypatch.setattr(Path, name, forbidden)
    contexts = (
        ContextReference("g", "global", "path", '"/old/shared/rules"'),
        ContextReference("p", "project", "file", '"/old/p/AGENTS.md"', project_id="p"),
        ContextReference("s", "session", "path", '"/old/p/file"', project_id="p", session_id="s"),
        ContextReference("text", "global", "text", '"mention /old/p unchanged"'),
        ContextReference("complex", "global", "file", '{"path":"/old/shared/x"}'),
        ContextReference("boundary", "global", "path", '"/old/sharedish/x"'),
    )
    data = inventory(ProjectReference("p", "/old/p"), contexts=contexts)
    before = asdict(data)
    result = plan_paths(
        data,
        (ProjectDecision("p", "map", "/new/p"),),
        ("/new",),
        (RootMapping("/old/shared", "/new/shared"),),
    )
    assert [c.destination for c in result.contexts] == [
        "/new/shared/rules",
        "/new/p/AGENTS.md",
        "/new/p/file",
        None,
        None,
        None,
    ]
    assert [c.status for c in result.contexts] == ["mapped_candidate"] * 3 + [
        "untouched_non_path",
        "review_required",
        "review_required",
    ]
    assert asdict(data) == before
    assert all(c.availability == "not_checked" for c in result.contexts)
    assert result.activation_allowed is False


def test_detached_project_context_not_rescued_by_global_mapping():
    data = inventory(
        ProjectReference("p", "/old/p"),
        contexts=(ContextReference("c", "project", "file", '"/old/p/a"', project_id="p"),),
    )
    result = plan_paths(
        data, (ProjectDecision("p", "detach"),), ("/new",), (RootMapping("/old", "/new"),)
    )
    assert result.contexts[0].status == "detached_project"
    assert result.contexts[0].destination is None


@pytest.mark.parametrize(
    "context",
    [
        ContextReference("c", "project", "path", '"/a"'),
        ContextReference("c", "global", "path", '"/a"', project_id="p"),
        ContextReference("c", "session", "path", '"/a"', project_id="p"),
        ContextReference("c", "unknown", "path", '"/a"'),
    ],
)
def test_invalid_scope_ownership(context):
    with pytest.raises(ValueError):
        plan_paths(
            inventory(ProjectReference("p", "/old/p"), contexts=(context,)),
            (ProjectDecision("p", "detach"),),
            (),
        )


def test_incomplete_or_unsupported_inventory_rejected():
    for data in (MappingInventory(complete=False), MappingInventory(schema_policy="unknown")):
        with pytest.raises(ValueError):
            plan_paths(data, (), ())


def test_empty_and_detached_plans_need_no_local_root():
    result = plan_paths(
        inventory(ProjectReference("p", None)), (ProjectDecision("p", "detach"),), ()
    )
    assert result.projects[0].source is None
    with pytest.raises(ValueError):
        plan_paths(
            inventory(ProjectReference("p", "/old/p")), (ProjectDecision("p", "map", "/new/p"),), ()
        )


def test_explicit_project_override_only_applies_to_owned_context():
    data = inventory(
        ProjectReference("p", "/old/p"),
        contexts=(
            ContextReference("g", "global", "path", '"/old/p/a"'),
            ContextReference("p", "project", "path", '"/old/p/a"', project_id="p"),
        ),
    )
    result = plan_paths(
        data,
        (ProjectDecision("p", "map", "/new/override"),),
        ("/new",),
        (RootMapping("/old", "/new/generic"),),
    )
    assert [c.destination for c in result.contexts] == ["/new/generic/p/a", "/new/override/a"]


@pytest.mark.parametrize(
    "raw", ['"../relative"', '"/old/../escape"', '"/old//x"', "null", "123", "not-json"]
)
def test_uninterpretable_typed_values_remain_review_items(raw):
    data = inventory(contexts=(ContextReference("c", "global", "file", raw),))
    result = plan_paths(data, (), ("/new",), (RootMapping("/old", "/new"),))
    assert result.contexts[0].status == "review_required"
    assert result.contexts[0].reference.serialized_value == raw


def test_selected_root_overlap_and_duplicate_inventory_rejected():
    with pytest.raises(ValueError, match="collision"):
        plan_paths(inventory(), (), ("/new", "/new/nested"))
    with pytest.raises(ValueError, match="every project"):
        plan_paths(
            inventory(ProjectReference("p", None), ProjectReference("p", None)),
            (ProjectDecision("p", "detach"),),
            (),
        )


def test_source_db_archive_and_destination_home_unchanged(tmp_path, monkeypatch):
    import builtins
    import sqlite3
    import tarfile
    from contextlib import closing

    source = tmp_path / "source.db"
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("CREATE TABLE unknown_history(id TEXT, embedding BLOB)")
        conn.execute("INSERT INTO unknown_history VALUES ('stable-id', x'00ff10')")
        conn.commit()
    archive = tmp_path / "source.atcb"
    with tarfile.open(archive, "w") as bundle:
        bundle.add(source, arcname="atc.db")
    home = tmp_path / "new-home"
    home.mkdir()
    sentinel = home / "keep"
    sentinel.write_bytes(b"existing destination generation")
    paths = (source, archive, sentinel)
    before = [path.read_bytes() for path in paths]

    def forbidden(*args, **kwargs):
        raise AssertionError("Planner attempted IO")

    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", forbidden)
        guard.setattr(sqlite3, "connect", forbidden)
        guard.setattr(tarfile, "open", forbidden)
        result = plan_paths(
            inventory(ProjectReference("p", str(tmp_path / "old"))),
            (ProjectDecision("p", "map", str(home / "repo")),),
            (str(home),),
        )
    assert result.activation_allowed is False
    assert [path.read_bytes() for path in paths] == before
    assert sorted(path.name for path in home.iterdir()) == ["keep"]
