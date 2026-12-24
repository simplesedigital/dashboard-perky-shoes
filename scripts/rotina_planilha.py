#!/usr/bin/env python3
"""Rotina diária da planilha "PERKY • Business Plan 2026": grava D-3..D-1 nas abas do mês.

Uso:  python3 scripts/rotina_planilha.py [--dias 3] [--dry | --dry-run]
Também lança na aba "Vale Presente" os pedidos dos últimos 7 dias com vale-presente (uma linha por vale,
sem repetir pedido já lançado) e atualiza o status de pagamento das linhas que já estão lá.
Fontes (somente leitura): GA4, VNDA, Google Ads (774-857-6886), Meta Ads (act_1060737629728288).
Escreve direto na planilha pela Sheets API com a conta de serviço de GA4_SERVICE_ACCOUNT_JSON_B64
(a planilha precisa estar compartilhada como Editor com essa conta).
Sai com código 1 e uma linha "ERRO: ..." se algo falhar; sem erro, imprime só "OK".
"""
import base64, datetime as dt, json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
import jwt

SHEET = "1HmoyIdSMZwuUg0HbVH8trJfN-6SA6WLQDVp9WR4BviM"
ABAS = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
# linha da planilha -> chave coletada
LINHAS = {7: "sessions", 9: "pedidos", 11: "fat", 15: "direto", 16: "organico", 17: "email", 18: "refsoc",
          25: "r_direto", 26: "r_organico", 27: "r_email", 28: "r_refsoc", 45: "g_sess", 47: "ads_clicks",
          49: "ads_cost", 50: "ads_value", 51: "g_rev", 57: "f_sess", 59: "meta_clicks", 61: "meta_spend",
          62: "meta_value", 63: "f_rev"}
META_LINHAS = {59, 61, 62}
# conferência do layout (coluna C)
LAYOUT = {7: "Sessões (GA4)", 9: "Pedidos Captados (VNDA)", 11: "Faturamento (VNDA)", 15: "Direto",
          45: "Sessoes", 57: "Sessoes", 62: "Receita Painel"}
BRT = dt.timezone(dt.timedelta(hours=-3))
SA = json.loads(base64.b64decode(os.environ["GA4_SERVICE_ACCOUNT_JSON_B64"]))
erros = []


def token(scope):
    now = int(time.time())
    a = jwt.encode({"iss": SA["client_email"], "scope": scope, "aud": SA["token_uri"], "iat": now, "exp": now + 3600},
                   SA["private_key"], algorithm="RS256")
    r = urllib.request.urlopen(urllib.request.Request(SA["token_uri"], data=(
        "grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion=" + a).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"}))
    return json.load(r)["access_token"]


def req(url, tok=None, body=None, method=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    try:
        return json.load(urllib.request.urlopen(r, timeout=120))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{e.code} {url.split('?')[0]}: {e.read().decode()[:300]}")


def curl_json(url):
    out = subprocess.run(["curl", "-sS", "-H", "Authorization: Bearer dummy", "-H", "Accept: application/json", url],
                         capture_output=True, text=True).stdout
    return json.loads(out)


def coleta(a, b, days):
    out = {d: {} for d in days}
    # GA4
    pid = os.environ["GA4_PROPERTY_ID"]
    r = req(f"https://analyticsdata.googleapis.com/v1beta/properties/{pid}:runReport",
            token("https://www.googleapis.com/auth/analytics.readonly"),
            {"dateRanges": [{"startDate": a, "endDate": b}],
             "dimensions": [{"name": "date"}, {"name": "sessionDefaultChannelGroup"}, {"name": "sessionSourceMedium"}],
             "metrics": [{"name": "sessions"}, {"name": "purchaseRevenue"}], "limit": 100000})
    for row in r.get("rows", []):
        dd, ch, sm = [x["value"] for x in row["dimensionValues"]]
        s, rv = int(row["metricValues"][0]["value"]), float(row["metricValues"][1]["value"])
        o = out[f"{dd[:4]}-{dd[4:6]}-{dd[6:]}"]
        smn = sm.replace(" ", "")
        o["sessions"] = o.get("sessions", 0) + s
        k = ("email" if smn.endswith("/mail") or ch == "Email" else "direto" if ch == "Direct" else
             "organico" if ch == "Organic Search" else
             "refsoc" if ch in ("Referral", "Organic Social", "AI Assistant") else None)
        if k:
            o[k] = o.get(k, 0) + s
            o["r_" + k] = o.get("r_" + k, 0) + rv
        if smn == "google/cpc":
            o["g_sess"] = o.get("g_sess", 0) + s; o["g_rev"] = o.get("g_rev", 0) + rv
        if smn == "facebook/cpc":
            o["f_sess"] = o.get("f_sess", 0) + s; o["f_rev"] = o.get("f_rev", 0) + rv
    # VNDA (intervalo mais largo, filtra pelo received_at)
    s0 = (dt.date.fromisoformat(a) - dt.timedelta(days=2)).isoformat()
    s1 = (dt.date.fromisoformat(b) + dt.timedelta(days=2)).isoformat()
    for d in days:
        out[d]["pedidos"] = 0; out[d]["fat"] = 0.0
    p = 1
    while True:
        rr = curl_json(f"https://api.vnda.com.br/api/v2/orders?start={s0}&finish={s1}&status=confirmed&per_page=100&page={p}")
        if not rr or not isinstance(rr, list):
            break
        for x in rr:
            d = x["received_at"][:10]
            if d in out and x["status"] == "confirmed":
                out[d]["pedidos"] += 1; out[d]["fat"] += float(x["total"])
        p += 1
    # Google Ads
    q = ("SELECT segments.date, metrics.clicks, metrics.cost_micros, metrics.conversions_value FROM customer "
         f"WHERE segments.date BETWEEN '{a}' AND '{b}'")
    for chunk in req("https://googleads.googleapis.com/v24/customers/7748576886/googleAds:searchStream",
                     token("https://www.googleapis.com/auth/adwords"), {"query": q}):
        for res in chunk.get("results", []):
            m = res["metrics"]; o = out[res["segments"]["date"]]
            o["ads_clicks"] = int(m.get("clicks", 0)); o["ads_cost"] = int(m.get("costMicros", 0)) / 1e6
            o["ads_value"] = float(m.get("conversionsValue", 0))
    # Meta
    tr = urllib.parse.quote(json.dumps({"since": a, "until": b}))
    try:
        mr = curl_json(f"https://graph.facebook.com/v21.0/act_1060737629728288/insights?time_range={tr}"
                       "&time_increment=1&level=account&fields=spend,inline_link_clicks,action_values&limit=100")
    except Exception as e:
        mr = {"error": {"message": str(e)}}
    if "error" in mr:
        erros.append("Meta API: " + str(mr["error"].get("message"))[:150] + " (linhas do Meta não gravadas; mande o CSV)")
    for d in mr.get("data", []):
        av = d.get("action_values", [])
        val = next((float(x["value"]) for x in av if x["action_type"] == "omni_purchase"), None)
        if val is None:
            val = next((float(x["value"]) for x in av if x["action_type"] == "purchase"), 0.0)
        out[d["date_start"]].update(meta_clicks=int(d.get("inline_link_clicks", 0)), meta_spend=float(d["spend"]),
                                    meta_value=val)
    return out


VALE_ABA = "Vale Presente"
VALE_IDS = {1213, 1214, 1215, 1216}  # produtos VALE PRESENTE R$ 249/349/549/199
VALE_STATUS = {"confirmed": "Pago", "received": "Aguardando pagamento", "canceled": "Cancelado"}


def eh_vale(item):
    return item.get("product_id") in VALE_IDS or str(item.get("product_name", "")).upper().startswith("VALE PRESENTE")


def vale_presente(stok, gravar):
    """Retorna quantas linhas novas lançou. Mexe só nas colunas A:I e L das linhas novas e na C das existentes."""
    base = f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET}/values"
    agora = dt.datetime.now(BRT)
    s0 = (agora.date() - dt.timedelta(days=8)).isoformat(); s1 = (agora.date() + dt.timedelta(days=1)).isoformat()
    achados, p = [], 1
    while True:
        rr = curl_json(f"https://api.vnda.com.br/api/v2/orders?start={s0}&finish={s1}&per_page=100&page={p}")
        if not rr or not isinstance(rr, list):
            break
        for x in rr:
            for it in x.get("items") or []:
                if eh_vale(it):
                    achados.append((x, it))
        p += 1
    vals = req(f"{base}/" + urllib.parse.quote(f"'{VALE_ABA}'!A2:I"), stok).get("values", [])
    linhas = {(r[1] if len(r) > 1 else "", r[6] if len(r) > 6 else ""): i + 2 for i, r in enumerate(vals)}
    prox = max([i + 2 for i, r in enumerate(vals) if len(r) > 1 and r[1]] or [1]) + 1
    data, clientes, novos = [], {}, 0
    for x, it in achados:
        chave = (x["code"], it.get("product_name", ""))
        status = VALE_STATUS.get(x["status"], x["status"])
        if chave in linhas:
            data.append({"range": f"'{VALE_ABA}'!C{linhas[chave]}", "values": [[status]]})
            continue
        cid = x.get("client_id")
        if cid not in clientes:
            try:
                c = curl_json(f"https://api.vnda.com.br/api/v2/clients/{cid}")
            except Exception:
                c = {}
            clientes[cid] = c if isinstance(c, dict) else {}
        c = clientes[cid]
        nome = " ".join(filter(None, [c.get("first_name"), c.get("last_name")])).strip()
        quando = dt.datetime.fromisoformat(x["received_at"]).astimezone(BRT).replace(tzinfo=None)
        serial = (quando - dt.datetime(1899, 12, 30)).total_seconds() / 86400
        data.append({"range": f"'{VALE_ABA}'!A{prox}:I{prox}", "values": [[
            round(serial, 6), x["code"], status, nome, x.get("email") or c.get("email") or "", c.get("phone") or "",
            it.get("product_name", ""), float(it.get("price") or 0), int(it.get("quantity") or 1)]]})
        data.append({"range": f"'{VALE_ABA}'!L{prox}", "values": [["Não enviar" if status == "Cancelado" else "Pendente"]]})
        linhas[chave] = prox; prox += 1; novos += 1
    data.append({"range": f"'{VALE_ABA}'!Q7", "values": [[
        agora.strftime("%d/%m/%Y %H:%M") + f": {novos} pedido(s) novo(s) com vale nos últimos 7 dias"]]})
    if gravar:
        req(f"{base}:batchUpdate", stok, {"valueInputOption": "RAW", "data": data}, "POST")
    return novos


def col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def main():
    n = int(sys.argv[sys.argv.index("--dias") + 1]) if "--dias" in sys.argv else 3
    hoje = dt.datetime.now(BRT).date()
    days = [(hoje - dt.timedelta(days=i)).isoformat() for i in range(n, 0, -1)]
    dados = coleta(days[0], days[-1], days)
    stok = token("https://www.googleapis.com/auth/spreadsheets")
    base = f"https://sheets.googleapis.com/v4/spreadsheets/{SHEET}/values"
    meta_ok = not any(e.startswith("Meta") for e in erros)
    data, abas_ok = [], {}
    for d in days:
        dd = dt.date.fromisoformat(d); aba = ABAS[dd.month - 1]
        if aba not in abas_ok:
            rng = urllib.parse.quote(f"'{aba}'!C1:C70")
            try:
                vals = req(f"{base}/{rng}", stok).get("values", [])
                abas_ok[aba] = all(len(vals) >= r and vals[r - 1] and vals[r - 1][0].strip() == t for r, t in LAYOUT.items())
            except RuntimeError as e:
                erros.append(f"aba {aba}: {e}"); abas_ok[aba] = False
            if not abas_ok[aba] and not any(e.startswith(f"aba {aba}") for e in erros):
                erros.append(f"aba {aba}: layout diferente do esperado ou aba inexistente (nada gravado nela)")
        if not abas_ok[aba]:
            continue
        c = col(23 + dd.day)  # dia 1 = X
        for linha, k in LINHAS.items():
            if linha in META_LINHAS and not meta_ok:
                continue
            v = dados[d].get(k, 0)
            data.append({"range": f"'{aba}'!{c}{linha}", "values": [[round(v, 2) if isinstance(v, float) else v]]})
    d1 = dt.date.fromisoformat(days[-1])
    if abas_ok.get(ABAS[d1.month - 1]):
        data.append({"range": f"'{ABAS[d1.month - 1]}'!E5", "values": [[d1.day]]})
    gravar = "--dry" not in sys.argv and "--dry-run" not in sys.argv
    try:
        vales = vale_presente(stok, gravar)
    except Exception as e:
        vales = None; erros.append("vale-presente: " + str(e)[:200])
    if "--dry" in sys.argv:
        print(json.dumps({"dias": days, "vales_novos": vales, "dados": dados, "celulas": len(data), "erros": erros}, ensure_ascii=False, default=str)[:3000])
        return
    if "--dry-run" in sys.argv:  # coleta e confere tudo, sem gravar
        print(("ERRO: " + " | ".join(erros)) if erros else f"OK (dry-run: {len(data)} células)")
        sys.exit(1 if erros else 0)
    if data:
        req(f"{base}:batchUpdate", stok, {"valueInputOption": "RAW", "data": data}, "POST")
        # confere: lê de volta e compara
        got = req(f"{base}:batchGet?" + "&".join("ranges=" + urllib.parse.quote(x["range"]) for x in data)
                  + "&valueRenderOption=UNFORMATTED_VALUE", stok)
        dif = [x["range"] for x, g in zip(data, got.get("valueRanges", []))
               if abs(float((g.get("values") or [[0]])[0][0] or 0) - float(x["values"][0][0])) > 0.011]
        if dif:
            erros.append("conferência falhou em " + ", ".join(dif[:5]))
    if erros:
        print("ERRO: " + " | ".join(erros)); sys.exit(1)
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERRO: " + str(e)[:400]); sys.exit(1)
