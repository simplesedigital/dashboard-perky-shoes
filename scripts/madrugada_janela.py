"""Move a janela dos cupons de madrugada (dez/2026) para a noite de hoje (20h -> 8h do dia seguinte).
Rodar diariamente depois das 8h (horário de Brasília). Só mexe no ciclo cuja noite 2 ou 3 começa hoje."""
import json, subprocess, datetime, sys
CICLOS = {1487: "2026-12-14", 1489: "2026-12-17", 1490: "2026-12-20", 1491: "2026-12-23", 1492: "2026-12-26", 1493: "2026-12-29"}
hoje = datetime.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else (datetime.datetime.utcnow() - datetime.timedelta(hours=3)).date()
for did, d1 in CICLOS.items():
    n = (hoje - datetime.date.fromisoformat(d1)).days
    if n in (1, 2):
        amanha = hoje + datetime.timedelta(days=1)
        body = json.dumps({"start_at": f"{hoje}T20:00:00-03:00", "end_at": f"{amanha}T08:00:00-03:00"})
        code = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "PATCH",
                               f"https://api.vnda.com.br/api/v2/discounts/{did}", "-H", "Accept: application/json",
                               "-H", "Content-Type: application/json", "-d", body], capture_output=True, text=True).stdout
        print(f"desconto {did}: noite {n+1} -> {hoje} 20h a {amanha} 08h | HTTP {code}")
print("ok", hoje)
