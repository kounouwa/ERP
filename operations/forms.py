from django import forms
from django.utils import timezone

STAGES = ("需求提出", "范围确认", "项目评估", "报价", "报价确认", "蓝图设计", "蓝图确认",
          "开发", "配置", "实施", "测试", "试运行", "验收", "售后")


def money(**kwargs):
    return forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, **kwargs)


class EntryForm(forms.Form):
    day = forms.DateField()
    stage = forms.ChoiceField(choices=[(stage, stage) for stage in STAGES])
    task = forms.CharField(max_length=120)
    description = forms.CharField(max_length=255)
    minutes = forms.IntegerField(min_value=0, max_value=1440)
    expense = money()

    def clean(self):
        data = super().clean()
        if data.get("day") and data["day"] > timezone.localdate():
            raise forms.ValidationError("不能填报未来日期。")
        if not (data.get("minutes") or data.get("expense")):
            raise forms.ValidationError("工时或费用至少一项大于零。")
        return data


class BudgetForm(forms.Form):
    amount = money()
    note = forms.CharField(max_length=255)


class ReviewForm(forms.Form):
    decision = forms.ChoiceField(choices=[("approved", "通过"), ("returned", "退回")])
    note = forms.CharField(max_length=255, required=False)

    def clean(self):
        data = super().clean()
        if data.get("decision") == "returned" and not data.get("note"):
            raise forms.ValidationError("退回时请填写原因。")
        return data


class PostForm(forms.Form):
    rate = money(required=False)


class AllocationForm(forms.Form):
    reference = forms.CharField(max_length=64)
    department = forms.CharField(max_length=80)
    start = forms.DateField()
    end = forms.DateField()
    amount = money()

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            raise forms.ValidationError("开始日期必须早于或等于结束日期。")
        if not data.get("amount"):
            raise forms.ValidationError("分摊金额必须大于零。")
        return data


class ResourceNoteForm(forms.Form):
    note = forms.CharField(max_length=255)
