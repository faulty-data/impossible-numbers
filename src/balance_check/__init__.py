"""Balance screen: are a randomized study's baseline arms more alike, or less alike, than
random allocation makes them? A hit is a lead for the confirming step, never a finding."""
from .screen import BalanceDesign, BalanceHit, BalanceParams, BalanceResult, Variable, screen_table

__all__ = ["BalanceDesign", "BalanceHit", "BalanceParams", "BalanceResult", "Variable",
           "screen_table"]
