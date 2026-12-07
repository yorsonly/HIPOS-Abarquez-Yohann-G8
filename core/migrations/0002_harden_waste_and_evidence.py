from decimal import Decimal

from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import migrations, models

import core.validators


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="wasterecord",
            name="estimated_quantity",
            field=models.DecimalField(
                decimal_places=2,
                max_digits=9,
                validators=[MinValueValidator(Decimal("0.01"))],
            ),
        ),
        migrations.AlterField(
            model_name="wasterecord",
            name="unit",
            field=models.CharField(
                choices=[
                    ("bags", "Bags"),
                    ("kg", "Kilograms (kg)"),
                    ("items", "Items"),
                    ("liters", "Liters (L)"),
                ],
                default="bags",
                max_length=24,
            ),
        ),
        migrations.AddConstraint(
            model_name="wasterecord",
            constraint=models.CheckConstraint(
                condition=models.Q(estimated_quantity__gte=Decimal("0.01")),
                name="minimum_waste_quantity",
            ),
        ),
        migrations.AlterField(
            model_name="photoevidence",
            name="image",
            field=models.ImageField(
                upload_to="evidence/%Y/%m/",
                validators=[
                    FileExtensionValidator(["jpg", "jpeg", "png", "webp"]),
                    core.validators.validate_image_size,
                ],
            ),
        ),
    ]
