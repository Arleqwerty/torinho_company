from datetime import date
from decimal import Decimal
import io
from django.contrib import messages
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
import openpyxl
from openpyxl.styles import Font

from accounts.models import ModuleKey
from accounts.permissions import has_module_permission, module_required
from .models import AccountingConfig, AccountingPeriod, ChartAccount, JournalEntry
from .services import (
    build_financial_statements,
    calculate_purchase_taxes,
    create_journal_entry,
    get_account_ledger,
    reverse_journal_entry,
    validate_journal_entry,
)


@module_required(ModuleKey.CONTABILIDAD, "view")
def journal_list_view(request):
    q = (request.GET.get("q") or "").strip()
    source = (request.GET.get("source") or "").strip()
    status = (request.GET.get("status") or "").strip()

    qs = JournalEntry.objects.prefetch_related("lines").select_related("created_by", "validated_by")
    if q:
        qs = qs.filter(
            Q(entry_number__icontains=q)
            | Q(description__icontains=q)
            | Q(source_code__icontains=q)
        )
    if source:
        qs = qs.filter(source_type=source)
    if status:
        qs = qs.filter(status=status)

    entries = qs[:150]
    active_entries = JournalEntry.objects.exclude(status=JournalEntry.Status.ANULADO)
    agg = active_entries.aggregate(deb=Sum("total_debit"), cred=Sum("total_credit"))
    sum_debit = agg["deb"] or Decimal("0.00")
    sum_credit = agg["cred"] or Decimal("0.00")
    pending_count = JournalEntry.objects.filter(status=JournalEntry.Status.BORRADOR).count()

    accounts = ChartAccount.objects.filter(active=True, is_postable=True)
    ctx = {
        "entries": entries,
        "sum_debit": sum_debit,
        "sum_credit": sum_credit,
        "is_balanced": sum_debit == sum_credit,
        "pending_count": pending_count,
        "total_entries": JournalEntry.objects.count(),
        "q": q,
        "source": source,
        "status": status,
        "source_choices": JournalEntry.SourceType.choices,
        "status_choices": JournalEntry.Status.choices,
        "accounts": accounts,
        "today": timezone.localdate().isoformat(),
        "can_create": has_module_permission(request.user, ModuleKey.CONTABILIDAD, "create"),
        "can_approve": has_module_permission(request.user, ModuleKey.CONTABILIDAD, "approve"),
    }
    if request.headers.get("HX-Request"):
        return render(request, "accounting/_journal_entries.html", ctx)
    return render(request, "accounting/journal_list.html", ctx)


@module_required(ModuleKey.CONTABILIDAD, "create")
@require_POST
def journal_create_manual_view(request):
    entry_date_raw = request.POST.get("entry_date") or ""
    description = (request.POST.get("description") or "").strip()
    codes = request.POST.getlist("account_code[]")
    debits = request.POST.getlist("debit[]")
    credits = request.POST.getlist("credit[]")
    memos = request.POST.getlist("memo[]")

    try:
        entry_date = date.fromisoformat(entry_date_raw) if entry_date_raw else timezone.localdate()
        lines = []
        for idx in range(len(codes)):
            lines.append(
                {
                    "account_code": codes[idx],
                    "debit": debits[idx] if idx < len(debits) and debits[idx] else "0",
                    "credit": credits[idx] if idx < len(credits) and credits[idx] else "0",
                    "memo": memos[idx] if idx < len(memos) else "",
                }
            )
        status = (
            JournalEntry.Status.VALIDADO
            if has_module_permission(request.user, ModuleKey.CONTABILIDAD, "approve")
            else JournalEntry.Status.BORRADOR
        )
        entry = create_journal_entry(
            entry_date=entry_date,
            source_type=JournalEntry.SourceType.MANUAL,
            description=description or "Asiento contable manual",
            lines=lines,
            status=status,
            created_by=request.user,
            request=request,
        )
        messages.success(request, f"Asiento {entry.entry_number} registrado y cuadrado (Bs {entry.total_debit}).")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("accounting:journal_list")


@module_required(ModuleKey.CONTABILIDAD, "approve")
@require_POST
def journal_validate_view(request, pk: int):
    entry = get_object_or_404(JournalEntry, pk=pk)
    try:
        validate_journal_entry(entry, request.user, request=request)
        messages.success(request, f"Asiento {entry.entry_number} validado.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("accounting:journal_list")


@module_required(ModuleKey.CONTABILIDAD, "approve")
@require_POST
def journal_reverse_view(request, pk: int):
    entry = get_object_or_404(JournalEntry, pk=pk)
    try:
        rev = reverse_journal_entry(entry, request.user, reason="Reversión desde Libro Diario", request=request)
        messages.warning(request, f"Asiento {entry.entry_number} anulado y revertido con {rev.entry_number}.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("accounting:journal_list")


@module_required(ModuleKey.CONTABILIDAD, "view")
def ledger_view(request):
    accounts = list(ChartAccount.objects.filter(active=True).order_by("code"))
    acc_id = request.GET.get("account_id")
    selected = None
    if acc_id:
        selected = next((a for a in accounts if str(a.pk) == str(acc_id)), None)
    if selected is None:
        selected = next((a for a in accounts if a.code == "1131"), accounts[0] if accounts else None)

    today = timezone.localdate()
    default_from = today.replace(day=1).isoformat()
    from_str = request.GET.get("from", default_from)
    to_str = request.GET.get("to", today.isoformat())
    only_validated = request.GET.get("validated") == "1"

    date_from = date.fromisoformat(from_str) if from_str else None
    date_to = date.fromisoformat(to_str) if to_str else None

    ledger = (
        get_account_ledger(selected, date_from=date_from, date_to=date_to, only_validated=only_validated)
        if selected
        else None
    )
    return render(
        request,
        "accounting/ledger.html",
        {
            "accounts": accounts,
            "selected": selected,
            "ledger": ledger,
            "from_str": from_str,
            "to_str": to_str,
            "only_validated": only_validated,
        },
    )


@module_required(ModuleKey.CONTABILIDAD, "view")
def accounts_config_view(request):
    cfg = AccountingConfig.get_solo()
    accounts = ChartAccount.objects.all().order_by("code")
    can_edit = has_module_permission(request.user, ModuleKey.CONTABILIDAD, "edit")
    return render(
        request,
        "accounting/accounts_config.html",
        {
            "cfg": cfg,
            "accounts": accounts,
            "sales_modes": AccountingConfig.SalesTaxMode.choices,
            "can_edit": can_edit,
        },
    )


@module_required(ModuleKey.CONTABILIDAD, "edit")
@require_POST
def update_config_view(request):
    cfg = AccountingConfig.get_solo()
    try:
        cfg.iva_rate = Decimal(request.POST.get("iva_rate") or "0.13")
        cfg.iue_retention_rate = Decimal(request.POST.get("iue_retention_rate") or "0.08")
        cfg.it_retention_rate = Decimal(request.POST.get("it_retention_rate") or "0.03")
        mode = request.POST.get("sales_tax_mode")
        if mode in AccountingConfig.SalesTaxMode.values:
            cfg.sales_tax_mode = mode
        cfg.save()
        messages.success(request, "Reglas tributarias actualizadas correctamente.")
    except Exception as exc:
        messages.error(request, f"No se pudo guardar: {exc}")
    return redirect("accounting:accounts_config")


@module_required(ModuleKey.CONTABILIDAD, "create")
@require_POST
def create_account_view(request):
    code = (request.POST.get("code") or "").strip()
    name = (request.POST.get("name") or "").strip()
    account_type = request.POST.get("account_type") or ChartAccount.AccountType.GASTO
    subtype = request.POST.get("subtype") or ChartAccount.Subtype.RESULTADO
    normal_balance = request.POST.get("normal_balance") or ChartAccount.NormalBalance.DEBE

    if not code or not name:
        messages.error(request, "Código y nombre son obligatorios.")
        return redirect("accounting:accounts_config")
    if ChartAccount.objects.filter(code=code).exists():
        messages.error(request, f"Ya existe la cuenta {code}.")
        return redirect("accounting:accounts_config")

    ChartAccount.objects.create(
        code=code,
        name=name,
        account_type=account_type,
        subtype=subtype,
        normal_balance=normal_balance,
        is_postable=True,
    )
    messages.success(request, f"Cuenta {code} · {name} creada.")
    return redirect("accounting:accounts_config")


@module_required(ModuleKey.CONTABILIDAD, "view")
def simulate_purchase_htmx(request):
    cfg = AccountingConfig.get_solo()
    try:
        amount = Decimal(request.GET.get("amount") or "1000")
    except Exception:
        amount = Decimal("0.00")
    invoice_type = request.GET.get("invoice_type") or "con_factura"
    taxes = calculate_purchase_taxes(amount, invoice_type, cfg)
    return render(
        request,
        "accounting/_purchase_sim_preview.html",
        {
            "amount": amount,
            "invoice_type": invoice_type,
            "taxes": taxes,
            "cfg": cfg,
        },
    )


@module_required(ModuleKey.REPORTES, "view")
def financial_statements_view(request):
    today = timezone.localdate()
    from_str = request.GET.get("from", today.replace(day=1).isoformat())
    to_str = request.GET.get("to", today.isoformat())
    only_validated = request.GET.get("validated") == "1"

    date_from = date.fromisoformat(from_str) if from_str else None
    date_to = date.fromisoformat(to_str) if to_str else None
    fs = build_financial_statements(date_from=date_from, date_to=date_to, only_validated=only_validated)

    # Asegurar que el mes actual exista en AccountingPeriod para poder cerrarlo/abrirlo
    AccountingPeriod.objects.get_or_create(year=today.year, month=today.month)
    periods = AccountingPeriod.objects.select_related("closed_by")[:12]

    return render(
        request,
        "accounting/financial_statements.html",
        {
            "fs": fs,
            "from_str": from_str,
            "to_str": to_str,
            "only_validated": only_validated,
            "periods": periods,
            "can_close": has_module_permission(request.user, ModuleKey.CONTABILIDAD, "approve"),
        },
    )


@module_required(ModuleKey.REPORTES, "view")
def export_financial_excel_view(request):
    today = timezone.localdate()
    from_str = request.GET.get("from", today.replace(day=1).isoformat())
    to_str = request.GET.get("to", today.isoformat())
    only_validated = request.GET.get("validated") == "1"
    date_from = date.fromisoformat(from_str) if from_str else None
    date_to = date.fromisoformat(to_str) if to_str else None
    fs = build_financial_statements(date_from=date_from, date_to=date_to, only_validated=only_validated)

    wb = openpyxl.Workbook()
    bold = Font(bold=True)

    # Hoja 1: Balance General
    ws1 = wb.active
    ws1.title = "Balance General"
    ws1.append(["TORINHO EMBUTIDOS · BALANCE GENERAL", f"Al {to_str}"])
    ws1.append(["Código", "Cuenta", "Clasificación", "Saldo (Bs)"])
    for cell in ws1[2]:
        cell.font = bold
    for row in fs["activo_corriente"] + fs["activo_no_corriente"]:
        ws1.append([row["code"], row["name"], f"ACTIVO ({row['subtype']})", float(row["balance"])])
    ws1.append(["", "TOTAL ACTIVO", "", float(fs["total_activo"])])
    for row in fs["pasivo_corriente"] + fs["pasivo_no_corriente"]:
        ws1.append([row["code"], row["name"], f"PASIVO ({row['subtype']})", float(row["balance"])])
    for row in fs["patrimonio"]:
        ws1.append([row["code"], row["name"], "PATRIMONIO", float(row["balance"])])
    ws1.append(["3132", "Resultado de la Gestión", "PATRIMONIO", float(fs["resultado_gestion"])])
    ws1.append(["", "TOTAL PASIVO + PATRIMONIO", "", float(fs["total_pasivo_patrimonio"])])

    # Hoja 2: Estado de Resultados
    ws2 = wb.create_sheet("Estado de Resultados")
    ws2.append(["TORINHO EMBUTIDOS · ESTADO DE RESULTADOS", f"{from_str} al {to_str}"])
    ws2.append(["Código", "Cuenta", "Grupo", "Importe (Bs)"])
    for cell in ws2[2]:
        cell.font = bold
    for row in fs["ingresos"] + fs["costos"] + fs["gastos"]:
        ws2.append([row["code"], row["name"], row["account_type"].upper(), float(row["balance"])])
    ws2.append(["", "UTILIDAD BRUTA", "", float(fs["utilidad_bruta"])])
    ws2.append(["", "UTILIDAD NETA DEL PERÍODO", "", float(fs["utilidad_neta"])])

    # Hoja 3: Balance de Comprobación
    ws3 = wb.create_sheet("Sumas y Saldos")
    ws3.append(["Código", "Cuenta", "Debe (Bs)", "Haber (Bs)", "Saldo (Bs)"])
    for cell in ws3[1]:
        cell.font = bold
    for row in fs["trial_balance"]:
        ws3.append([row["code"], row["name"], float(row["debit"]), float(row["credit"]), float(row["balance"])])
    ws3.append(["", "TOTALES", float(fs["sum_debit"]), float(fs["sum_credit"]), ""])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    resp = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp["Content-Disposition"] = f'attachment; filename="TORINHO_Estados_Financieros_{to_str}.xlsx"'
    return resp


@module_required(ModuleKey.CONTABILIDAD, "approve")
@require_POST
def toggle_period_close_view(request, pk: int):
    period = get_object_or_404(AccountingPeriod, pk=pk)
    period.is_closed = not period.is_closed
    period.closed_by = request.user if period.is_closed else None
    period.closed_at = timezone.now() if period.is_closed else None
    period.save(update_fields=["is_closed", "closed_by", "closed_at"])
    messages.success(
        request,
        f"Período {period.year}-{period.month:02d} marcado como {'CERRADO' if period.is_closed else 'ABIERTO'}.",
    )
    return redirect("accounting:financial_statements")
