
import json
import os
import requests
import psycopg
from datetime import datetime
from pathlib import Path

BASE_API = "https://erp.dbsoftware.com.br/api/v1"
CACHE = Path("produtos_cache.json")

TOKEN = os.getenv("DBSOFTWARE_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN:
    raise SystemExit("ERRO: DBSOFTWARE_TOKEN não está configurado.")

if not DATABASE_URL:
    raise SystemExit("ERRO: DATABASE_URL não está configurado.")

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json"
}

sessao = requests.Session()
sessao.headers.update(HEADERS)

catalogo = []
total = 0
erros = []
pagina = 1
total_api = 0

conn = None

try:
    conn = psycopg.connect(DATABASE_URL)
    cursor = conn.cursor()

    while True:
        resposta = sessao.get(
            f"{BASE_API}/produtos",
            params={"page": pagina, "per_page": 100},
            timeout=60
        )
        resposta.raise_for_status()

        dados = resposta.json()
        lista = dados.get("data", [])

        total_api = int(
            dados.get("meta", {}).get("total", total_api)
        )

        if not lista:
            break

        ultima_pagina = int(
            dados.get("meta", {}).get("last_page", pagina)
        )

        print(
            f"\nPágina {pagina}/{ultima_pagina} "
            f"- {len(lista)} produtos"
        )

        for item in lista:
            produto_id = item.get("id")

            if not produto_id:
                continue

            try:
                detalhe = sessao.get(
                    f"{BASE_API}/produtos/{produto_id}",
                    timeout=45
                )
                detalhe.raise_for_status()

                produto = detalhe.json().get("data", {})

                if not produto or not produto.get("id"):
                    raise ValueError("Detalhe do produto vazio.")

                catalogo.append(produto)

                cursor.execute("""
                    INSERT INTO produtos (
                        id,
                        codigo_externo,
                        nome,
                        marca,
                        preco_custo,
                        preco_venda,
                        estoque,
                        atualizado_em
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        codigo_externo = EXCLUDED.codigo_externo,
                        nome = EXCLUDED.nome,
                        marca = EXCLUDED.marca,
                        preco_custo = EXCLUDED.preco_custo,
                        preco_venda = EXCLUDED.preco_venda,
                        estoque = EXCLUDED.estoque,
                        atualizado_em = EXCLUDED.atualizado_em
                """, (
                    produto.get("id"),
                    produto.get("codigo_externo"),
                    produto.get("nome"),
                    produto.get("marca"),
                    produto.get("preco_custo"),
                    produto.get("preco_venda"),
                    produto.get("estoque_atual"),
                    datetime.now()
                ))

                total += 1

            except Exception as e:
                erros.append({
                    "id": produto_id,
                    "erro": str(e)
                })
                print(f"ERRO no produto {produto_id}: {e}")

        print(f"Atualizados: {total} | Erros: {len(erros)}")
        pagina += 1

    if erros or (total_api and len(catalogo) != total_api):
        conn.rollback()

        relatorio = Path("erros_sincronizacao.json")
        relatorio.write_text(
            json.dumps(erros, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )

        print("\nATENÇÃO: houve falhas.")
        print("O banco Neon não foi atualizado.")
        print(f"Produtos obtidos: {len(catalogo)} de {total_api}")

    else:
        conn.commit()

        temporario = CACHE.with_suffix(".tmp")
        temporario.write_text(
            json.dumps(catalogo, ensure_ascii=False),
            encoding="utf-8"
        )
        temporario.replace(CACHE)

        print("\nCatálogo gravado no Neon com sucesso.")
        print("Cache local atualizado.")

finally:
    if conn:
        conn.close()

    sessao.close()

print("\n========== RESULTADO ==========")
print("Produtos atualizados:", total)
print("Erros:", len(erros))
print("Fim:", datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
