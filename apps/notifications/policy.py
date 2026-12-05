"""Server-owned categories; never trust a browser to classify mandatory messages.

Adding a category/channel requires a migration, explicit preference policy and tests.
No automatic subscription to platform events is installed in this version.
"""

from django.db import models


class Category(models.TextChoices):
    ACTIVITY = "activity", "Optional activity"
    ADMINISTRATIVE = "administrative", "Required administrative notice"


MANDATORY_CATEGORIES = frozenset({Category.ADMINISTRATIVE})
MAX_TITLE_LENGTH = 160
MAX_BODY_LENGTH = 4000
