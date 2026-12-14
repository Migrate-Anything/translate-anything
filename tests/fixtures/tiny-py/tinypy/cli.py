import click

from .config import dump, load


@click.command()
@click.argument("path")
@click.option("--key", default=None)
def main(path, key):
    data = load(path)
    click.echo(data.get(key) if key else dump(data))
