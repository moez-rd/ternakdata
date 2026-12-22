"""Run outputs: what a run keeps besides its log and its result, now the executed notebook
of a notebook's run. The run sends it with the run token of its transformation's own
catalog (PUT /run-outputs/v1/output, outputs_router.py); members read it on the run's
page. Outputs are kept in a bucket of their own (RunOutputStorage), apart from the
catalogs', since a transformation may move to another catalog; they go with their target.
"""

import json
import logging

import anyio
import nbformat
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import BUCKET_PREFIX
from control_plane.errors import ForbiddenError, InvalidRequestError
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, CatalogSubject
from control_plane.ports import ObjectStorageError, RunOutputNotFoundError, RunOutputStorage
from control_plane.runs.models import Run
from control_plane.runs.tokens import RunToken, TokenRefused, verify_catalog_token
from control_plane.targets.models import Target
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation

# Within the control plane's reach (s3/setup.py), and never a catalog's: theirs end in a UUID.
RUN_OUTPUTS_BUCKET = f"{BUCKET_PREFIX}run-outputs"
NOTEBOOK_TYPE = "application/x-ipynb+json"
# The runner checks it too (runners/python/src/python_runner/notebook.py).
MAX_OUTPUT = 20 * 1024 * 1024
RETRY_SECONDS = 10

logger = logging.getLogger(__name__)


async def prepare_storage(storage: RunOutputStorage) -> None:
    """Makes the storage ready, trying again until the object storage answers."""
    while True:
        try:
            await storage.prepare()
            return
        except ObjectStorageError as error:
            logger.warning("run outputs cannot be kept yet: %s", error)
            await anyio.sleep(RETRY_SECONDS)


def keeps_output(target: Target) -> bool:
    """Whether the target's runs keep an output: a transformation of a kind whose do."""
    return isinstance(target, Transformation) and kind_of(target.transformation_kind).output


async def keep_output(
    session: AsyncSession, issuer: Issuer, storage: RunOutputStorage, token: str, body: bytes
) -> None:
    """Keeps `body` as the output of the run `token` belongs to.

    Raises TokenRefused when the token is not a running run's, ForbiddenError when it is not
    the writer token of the transformation's own catalog or the run keeps no output, and
    InvalidRequestError when `body` is not a notebook.
    """
    verified = await verify_catalog_token(session, issuer, token)
    if not isinstance(verified, RunToken):
        raise TokenRefused("Only a run's token keeps its output")
    run = await session.get(Run, verified.run_id)
    target = await session.get(Target, run.target_id) if run is not None else None
    if run is None or target is None or not keeps_output(target):
        raise ForbiddenError(f"Run {verified.run_id} keeps no output")
    if verified.subject != CatalogSubject(target.catalog_id, Access.WRITE):
        raise ForbiddenError(
            "Only the token of the transformation's own catalog keeps the run's output"
        )
    check_notebook(body)
    await storage.put(target.id, run.id, body)


async def read_output(storage: RunOutputStorage, run: Run, target: Target) -> bytes:
    """The output the run kept. Raises RunOutputNotFoundError when it kept none."""
    if not keeps_output(target):
        raise RunOutputNotFoundError(f"Runs of {target.label} keep no output")
    return await storage.get(target.id, run.id)


def check_notebook(body: bytes) -> None:
    """Raises InvalidRequestError unless `body` is a notebook (nbformat 4)."""
    try:
        notebook = nbformat.reads(body.decode("utf-8"), as_version=nbformat.NO_CONVERT)
        if notebook.get("nbformat") != 4:
            raise ValueError("not nbformat 4")
        nbformat.validate(notebook)
    except UnicodeDecodeError, json.JSONDecodeError, ValueError, nbformat.ValidationError:
        raise InvalidRequestError("The output is not a notebook (nbformat 4)") from None
