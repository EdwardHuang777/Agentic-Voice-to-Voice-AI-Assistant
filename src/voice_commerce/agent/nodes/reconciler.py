"""Reconciler node. Owner: C.

Calls `voice_commerce.tools.reconcile.reconcile` (B) on catalog hits x web results. The node writes
NO matching code: it only applies the display policy (which price to show, when to attach a
conflict note) on top of B's Reconciliation objects.
"""
