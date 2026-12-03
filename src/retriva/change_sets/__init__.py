# SPDX-License-Identifier: Apache-2.0
"""Draft-then-commit change sets (Spec 052; ADR-051).

Every change is first prepared as a proposal in a per-session change set;
nothing touches business data until a person commits it.  Modules
implement the operation contract in :mod:`retriva.change_sets.operations`.
"""
