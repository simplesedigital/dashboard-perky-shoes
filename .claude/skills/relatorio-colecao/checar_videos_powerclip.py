#!/usr/bin/env python3
"""Checa quais produtos de uma tag da VNDA têm vídeo ativo no PowerClip (Performa).

Uso:
  python3 checar_videos_powerclip.py --tag lancamentos            # tabela por produto da tag
  python3 checar_videos_powerclip.py --tag lancamentos --clipes   # também lista todos os clipes ativos
  python3 checar_videos_powerclip.py --tag lancamentos --csv saida.csv

Fontes:
  - PowerClip: https://powerclip-media.performa.ai/v1/powerclip/manifest
      Parâmetros obrigatórios: store_dguid e domain. Sem `domain` a resposta é
      403 {"error":"missing request origin"}. Não precisa de chave nem de acesso ao site
      (o Cloudflare do perkyshoes.com não interfere). `route` é opcional e não muda a lista.
  - VNDA: GET https://api.vnda.com.br/api/v2/products?tag=<tag>
      Em ambientes onde o proxy injeta a credencial, nada mais é preciso. Caso contrário,
      defina as variáveis VNDA_TOKEN e VNDA_SHOP_HOST (ex.: www.perkyshoes.com).

Limitação: o manifest diz que o clipe existe e está ativo; não confirma que o popup
aparece na página. "Widget" = popup/vídeo na página do produto; "Slider" = vitrine de vídeos.
"""
import argparse, csv, json, os, sys, time, urllib.error, urllib.parse, urllib.request

STORE_DGUID = "D37778AC-B517-CFE7-CC3C-004D292168B3"  # identificador público da loja Perky na Performa
DOMAIN = "www.perkyshoes.com"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def get(url, headers=None, with_headers=False):
    h = {"Accept": "application/json", "User-Agent": UA}
    h.update(headers or {})
    for tent in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=90) as r:
                body = json.loads(r.read().decode())
                return (body, dict(r.headers)) if with_headers else body
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and tent < 5:
                time.sleep(int(e.headers.get("Retry-After") or 0) or 2 ** (tent + 1))
                continue
            detalhe = e.read().decode(errors="replace")[:300]
            sys.exit(f"Erro HTTP {e.code} em {url.split('?')[0]}: {detalhe}")


def manifest():
    q = urllib.parse.urlencode({"store_dguid": STORE_DGUID, "domain": DOMAIN})
    m = get(f"https://powerclip-media.performa.ai/v1/powerclip/manifest?{q}")
    return [c for c in m.get("clips", []) if c.get("publication_status") == "active"]


def produtos_da_tag(tag):
    extra = {}
    if os.environ.get("VNDA_TOKEN"):
        extra["Authorization"] = "Bearer " + os.environ["VNDA_TOKEN"]
    if os.environ.get("VNDA_SHOP_HOST"):
        extra["X-Shop-Host"] = os.environ["VNDA_SHOP_HOST"]
    prods, page = [], 1
    while True:
        url = f"https://api.vnda.com.br/api/v2/products?tag={urllib.parse.quote(tag)}&per_page=50&page={page}"
        body, h = get(url, extra, with_headers=True)
        prods += body
        pag = json.loads(h.get("X-Pagination") or h.get("x-pagination") or "{}")
        if not pag.get("next_page"):
            return prods
        page += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--clipes", action="store_true", help="lista também todos os clipes ativos da loja")
    ap.add_argument("--csv", help="salva a tabela por produto em CSV")
    a = ap.parse_args()

    clips = manifest()
    por_produto = {}
    for c in clips:
        por_produto.setdefault(str(c.get("product_platform_id")), []).append(c)

    prods = produtos_da_tag(a.tag)
    linhas = []
    for p in sorted(prods, key=lambda p: p["id"]):
        cs = sorted(por_produto.get(str(p["id"]), []), key=lambda c: c["created_at"])
        estoque = sum(max(v.get("stock") or 0, 0) for vv in p.get("variants", []) for v in vv.values())
        linhas.append({
            "id_vnda": p["id"],
            "produto": p["name"].strip(),
            "ativo_no_site": p.get("active"),
            "estoque": estoque,
            "tem_video": bool(cs),
            "onde_aparece": " e ".join(sorted({" + ".join(c.get("placements") or []) for c in cs})),
            "clipes": len(cs),
            "primeiro_clipe": cs[0]["created_at"][:10] if cs else "",
            "ultimo_clipe": cs[-1]["created_at"][:10] if cs else "",
            "url": p.get("url", ""),
        })

    com = sum(1 for l in linhas if l["tem_video"])
    print(f"Tag {a.tag}: {len(linhas)} produtos, {com} com vídeo ativo, {len(linhas) - com} sem vídeo.")
    print(f"Manifest: {len(clips)} clipes ativos na loja, {len(por_produto)} produtos com vídeo.\n")
    print("| ID VNDA | Produto | Ativo no site | Estoque | Vídeo | Onde aparece | Clipes | Criado em |")
    print("|---|---|---|---|---|---|---|---|")
    for l in sorted(linhas, key=lambda l: (l["tem_video"], l["id_vnda"])):
        datas = l["primeiro_clipe"] if l["primeiro_clipe"] == l["ultimo_clipe"] else f'{l["primeiro_clipe"]} e {l["ultimo_clipe"]}'
        print(f'| {l["id_vnda"]} | {l["produto"]} | {"sim" if l["ativo_no_site"] else "não"} | {l["estoque"]} | '
              f'{"sim" if l["tem_video"] else "**não**"} | {l["onde_aparece"] or "—"} | {l["clipes"]} | {datas or "—"} |')

    if a.clipes:
        print("\nClipes ativos da loja:\n")
        print("| ID VNDA | Produto | Onde aparece | Criado em |")
        print("|---|---|---|---|")
        for c in sorted(clips, key=lambda c: (int(c["product_platform_id"]) if str(c["product_platform_id"]).isdigit() else 0, c["created_at"])):
            print(f'| {c["product_platform_id"]} | {c.get("product_name") or "—"} | {" + ".join(c.get("placements") or [])} | {c["created_at"][:10]} |')

    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()) if linhas else ["id_vnda"])
            w.writeheader(); w.writerows(linhas)
        print(f"\nCSV salvo em {a.csv}")


if __name__ == "__main__":
    main()
