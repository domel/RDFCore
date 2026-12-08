# Releasing RDFCore

1. Update the version in `pyproject.toml`, `rdfcore/__init__.py`, the README
   installation example and `CHANGELOG.md`.
2. Run [Release candidate checks](https://github.com/domel/RDFCore/actions/workflows/release-check.yml)
   for the revision you intend to tag. Check the core suite and package
   installation on Python 3.10 and 3.14. Review the W3C reports for both pinned
   snapshots. Reports retain known RDF/XML failures and the workflow blocks
   failures outside the reviewed baseline.
3. Build with `python -m build` and check the wheel and source archive with
   `python -m twine check dist/*`. Install both artifacts outside the checkout
   and check that their versions match the source revision.
4. After release approval, create the matching `v<version>` tag and attach
   the reviewed wheel and source archive to the GitHub release. PyPI publication
   requires separate approval. If approved, upload the reviewed files with
   `python -m twine upload dist/*`.

If a release is faulty, publish a corrected patch version and retain the
original tag and artifacts. If the faulty version was published on PyPI, yank
it there so existing installations remain traceable.
