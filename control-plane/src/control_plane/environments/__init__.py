"""Environments: the Python packages a published version's runs get.

At publish, the version folder's requirements.txt is resolved into a lockfile, wheels
only (requirements.py). An environment is that lockfile installed: built once per
lockfile by an orchestrator, in a build container that may reach the internet, and
mounted read-only into the runs of every version with the same lockfile, which have none.
"""
