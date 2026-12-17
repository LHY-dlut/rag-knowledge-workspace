from tortoise import fields, migrations
from tortoise.migrations import operations as ops

from app.models import new_id


class Migration(migrations.Migration):
    dependencies = [("business", "0006_generated_artifacts")]
    initial = False
    operations = [
        ops.CreateModel(
            name="TopicMemory",
            fields=[
                ("id", fields.CharField(primary_key=True, max_length=36, default=new_id)),
                ("created_at", fields.DatetimeField(auto_now_add=True)),
                ("owner_id", fields.CharField(max_length=36, db_index=True)),
                ("kb_id", fields.CharField(max_length=36, db_index=True)),
                ("alias", fields.CharField(max_length=32)),
                ("subject", fields.CharField(max_length=100)),
            ],
            options={
                "table": "topicmemory",
                "app": "business",
                "pk_attr": "id",
                "unique_together": (("owner_id", "kb_id", "alias"),),
            },
            bases=[],
        )
    ]
