"""The Iceberg REST catalog as dlt uses it in a run."""

from typing import override

from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.exceptions import NamespaceAlreadyExistsError
from pyiceberg.typedef import EMPTY_DICT, Identifier, Properties


class RunCatalog(RestCatalog):
    """Creates a namespace only if it is not there.

    dlt creates its namespace in every run, and goes on when the answer is that it exists.
    The catalog server first looks whether the run's service account may create namespaces: one
    that may write only this namespace may not, and would be refused.
    """

    @override
    def create_namespace(
        self, namespace: str | Identifier, properties: Properties = EMPTY_DICT
    ) -> None:
        if self.namespace_exists(namespace):
            raise NamespaceAlreadyExistsError(f"Namespace {namespace} already exists")
        super().create_namespace(namespace, properties)
