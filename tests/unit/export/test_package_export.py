from types import SimpleNamespace

from modules.export.package_export import PackageExporter


def test_build_skill_package_manifest_matches_reader_contract():
    exporter = PackageExporter(db=None)
    skills = [
        SimpleNamespace(required_capabilities=["content.search", "memory.recall"]),
        SimpleNamespace(required_capabilities=["memory.recall", "workflow.trigger"]),
    ]
    categorized = {"research": [skills[0]], "operations": [skills[1]]}

    manifest = exporter._build_skill_package_manifest(  # pylint: disable=protected-access
        package_id="skills_export_test",
        skills=skills,
        categorized=categorized,
        ecosystem_id=1,
    )

    assert manifest["package_type"] == "skill"
    assert manifest["package_id"] == "skills_export_test"
    assert manifest["components"] == {"skills": 2, "categories": 2}
    assert manifest["categories"] == ["operations", "research"]
    assert manifest["required_capabilities"] == [
        "content.search",
        "memory.recall",
        "workflow.trigger",
    ]


def test_build_workflow_package_manifest_matches_reader_contract():
    exporter = PackageExporter(db=None)
    workflows = [
        SimpleNamespace(schedule_cron="0 * * * *"),
        SimpleNamespace(schedule_cron=None),
    ]

    manifest = exporter._build_workflow_package_manifest(  # pylint: disable=protected-access
        package_id="workflow_export_test",
        workflows=workflows,
        ecosystem_id=1,
    )

    assert manifest["package_type"] == "workflow"
    assert manifest["package_id"] == "workflow_export_test"
    assert manifest["components"] == {"workflows": 2, "scheduled": 1}
    assert manifest["required_agents"] == []
