"""Top-level `chopcast` CLI.

Subcommands:
  config show [--section X]    print the effective config
  config validate              check the config and exit
  paths                        print the resolved paths
  dashboard [--days N]         refresh data and start the dashboard
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, NoReturn

import click
import yaml

from chopcast.config import Settings
from chopcast.dashboard_launch import (
    DEFAULT_DAYS,
    LaunchError,
    dashboard_env,
    describe,
    enter_repo_root,
    exec_server,
    snapshot,
    window_is_current,
    windowed_copy,
)
from chopcast.errors import ChopcastError, ConfigError
from chopcast.logging import configure as configure_logging


@click.group(name="chopcast", help="ChopCast root CLI.")
def root() -> None:
    """Top-level group."""


@root.command("map", help="Generate a geospatial map of turbulence reports.")
@click.option("--model", type=int, default=None, help="Use predictions from this model ID instead of ground truth.")
@click.option("--output", type=click.Path(), default="turbulence_map.html", help="Output HTML file path.")
@click.option("--profile", default=None, help="Configuration profile to use.")
def map_reports(model: int | None, output: str, profile: str | None) -> None:
    try:
        settings = Settings.load(profile)
        configure_logging(settings.logging)
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)

    from chopcast.map.folium_app import generate_map
    from chopcast.registry.store import SqliteModelRegistry

    registry = SqliteModelRegistry(settings.to_paths().registry_db_path)
    try:
        out_path = generate_map(settings, registry, model_id=model, output_path=Path(output))
        click.echo(f"map successfully generated at: {out_path}")
    except Exception as e:
        click.echo(f"mapping failed: {e}", err=True)
        sys.exit(1)
    finally:
        registry.close()

@root.group(name="config", help="Inspect and validate configuration.")
def config_group() -> None:
    """Configuration subcommands."""


@config_group.command("show", help="Print the effective configuration.")
@click.option("--section", default=None, help="Show only this top-level section.")
def config_show(section: str | None) -> None:
    try:
        settings = Settings.load()
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)

    data: dict[str, Any] = settings.model_dump(mode="json")
    if section is not None:
        if section not in data:
            click.echo(f"unknown section: {section}", err=True)
            click.echo(f"available: {', '.join(sorted(data))}", err=True)
            sys.exit(2)
        data = {section: data[section]}
    click.echo(yaml.safe_dump(data, sort_keys=False).rstrip())


@config_group.command("validate", help="Validate the configuration and exit.")
def config_validate() -> None:
    try:
        Settings.load()
    except ConfigError as e:
        click.echo(f"invalid: {e}", err=True)
        sys.exit(1)
    click.echo("configuration is valid")


@root.group(name="train", help="Model training and experimentation.")
def train_group() -> None:
    """Training subcommands."""


@train_group.command("run", help="Train a new model version.")
@click.option("--version", required=True, help="Version string for the new model (e.g. v1).")
@click.option("--kind", "model_kind", default="baseline", type=click.Choice(["baseline", "transformer"]),
              help="baseline = TF-IDF + logistic regression; transformer = DistilBERT fine-tuning.")
@click.option("--profile", default=None, help="Configuration profile to use.")
def train_run(version: str, model_kind: str, profile: str | None) -> None:
    try:
        settings = Settings.load(profile)
        configure_logging(settings.logging)
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)

    from chopcast.training.orchestrator import run_training
    try:
        model_id = run_training(settings, version, model_kind=model_kind)
        click.echo(f"successfully trained and registered model {model_id}")
    except ChopcastError as e:
        click.echo(f"training error: {e}", err=True)
        sys.exit(1)
    except Exception as e:
        click.echo(f"unexpected training failure: {e}", err=True)
        sys.exit(1)
@root.group(name="eval", help="Model evaluation and comparison.")
def eval_group() -> None:
    """Evaluation subcommands."""


@eval_group.command("compare", help="Compare two model versions side-by-side.")
@click.argument("id_a", type=int)
@click.argument("id_b", type=int)
@click.option("--profile", default=None, help="Configuration profile to use.")
def eval_compare(id_a: int, id_b: int, profile: str | None) -> None:
    try:
        settings = Settings.load(profile)
        configure_logging(settings.logging)
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)

    from chopcast.evaluation.orchestrator import compare_models
    from chopcast.registry.store import SqliteModelRegistry

    registry = SqliteModelRegistry(settings.to_paths().registry_db_path)
    try:
        report = compare_models(settings, registry, id_a, id_b)
        click.echo(report)
    except ChopcastError as e:
        click.echo(f"evaluation error: {e}", err=True)
        sys.exit(1)
    except Exception as e:
        click.echo(f"unexpected evaluation failure: {e}", err=True)
        sys.exit(1)
    finally:
        registry.close()

@root.command("paths", help="Print the resolved filesystem paths.")
def paths() -> None:
    try:
        settings = Settings.load()
        configure_logging(settings.logging)
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)
    p = settings.to_paths()
    rows = [
        ("root", p.root_path),
        ("raw_db", p.raw_db_path),
        ("raw_dir", p.raw_dir_path),
        ("processed_dir", p.processed_dir_path),
        ("features_dir", p.features_dir_path),
        ("models_dir", p.models_dir_path),
        ("registry_db", p.registry_db_path),
        ("runs_dir", p.runs_dir_path),
        ("logs_dir", p.logs_dir_path),
        ("backups_dir", p.backups_dir_path),
    ]
    width = max(len(name) for name, _ in rows)
    for name, path in rows:
        exists = "ok" if path.exists() else "missing"
        click.echo(f"  {name:<{width}}  {str(path):<60}  [{exists}]")


@root.command(
    "dashboard",
    help="Start the dashboard. By default it shows a fast copy of the newest days of data.",
)
@click.option("--port", default=8000, show_default=True, help="Port to listen on.")
@click.option("--host", default="127.0.0.1", show_default=True, help="Address to listen on.")
@click.option(
    "--days",
    default=DEFAULT_DAYS,
    show_default=True,
    help="Show only the newest N days (fast). 0 = everything (slow on a big database).",
)
@click.option(
    "--refresh-from",
    envvar="CHOPCAST_LIVE_DB",
    type=click.Path(path_type=Path, dir_okay=False),
    help="Live collector database to copy into data/raw first (or set CHOPCAST_LIVE_DB).",
)
@click.option("--profile", default=None, help="Configuration profile to use.")
def dashboard_command(port: int, host: str, days: int, refresh_from: Path | None, profile: str | None) -> None:
    try:
        enter_repo_root()
        settings = Settings.load(profile)
        configure_logging(settings.logging)
        p = settings.to_paths()
        raw_db = p.raw_db_path
        if refresh_from:
            click.echo(f"Copying {refresh_from} -> {raw_db} ...")
            snapshot(refresh_from, raw_db)
        if not raw_db.is_file():
            raise LaunchError(
                f"No database at {raw_db}. Copy the collector's database in with "
                "--refresh-from PATH (or set CHOPCAST_LIVE_DB)."
            )
        shown = raw_db
        if days > 0:
            shown = raw_db.with_name("recent.db")
            if window_is_current(raw_db, shown, days):
                click.echo(f"Using the {days}-day copy at {shown} (up to date).")
            else:
                click.echo(f"Building a fast copy of the newest {days} days ...")
                windowed_copy(raw_db, shown, days)
        count, newest = describe(shown)
        click.echo(f"Data: {count:,} reports, newest {newest or 'unknown'}")
        if not p.registry_db_path.is_file():
            click.echo("No trained model yet. Train one: chopcast train run --version v1 --kind baseline")
        click.echo(f"Dashboard: http://{host}:{port}  (Ctrl+C to stop)")
        exec_server(p.root_path, dashboard_env(p.root_path, shown, p.registry_db_path, days), host, port)
    except ConfigError as e:
        click.echo(f"config error: {e}", err=True)
        sys.exit(2)
    except LaunchError as e:
        click.echo(str(e), err=True)
        sys.exit(1)


def main() -> NoReturn:
    try:
        root(obj={})
    except ChopcastError as e:
        click.echo(f"error: {e}", err=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
