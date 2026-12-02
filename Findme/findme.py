from duckduckgo_search import DDGS
import time
from urllib.parse import quote

# Tu nombre completo y posibles variaciones
NOMBRE = "Roberto Gerardo Castillo Queralta"
VARIACIONES = [
    NOMBRE,
    "Roberto Gerardo Castillo",
    "Roberto Castillo Queralta",
    '"Roberto Gerardo Castillo Queralta"',  # búsqueda exacta
    "Roberto Castillo Queralta",
]

def buscar_duckduckgo(query, max_resultados=20):
    """Busca en DuckDuckGo y devuelve títulos + enlaces"""
    resultados = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_resultados):
                resultados.append({
                    "titulo": r.get("title"),
                    "enlace": r.get("href"),
                    "snippet": r.get("body")
                })
                time.sleep(0.8)  # respetar rate limit
    except Exception as e:
        print(f"Error en DuckDuckGo: {e}")
    return resultados

def main():
    todos_resultados = {}
    
    for query in VARIACIONES:
        print(f"\n🔍 Buscando: {query}")
        resultados = buscar_duckduckgo(query)
        todos_resultados[query] = resultados
        
        for r in resultados:
            print(f"  • {r['titulo']}")
            print(f"    {r['enlace']}")
            print(f"    {r['snippet'][:150]}...\n")
    
    # Guardar resultados en un archivo
    with open("resultados_busqueda.txt", "w", encoding="utf-8") as f:
        for query, lista in todos_resultados.items():
            f.write(f"\n=== Consulta: {query} ===\n")
            for r in lista:
                f.write(f"{r['titulo']}\n{r['enlace']}\n{r['snippet']}\n\n")
    
    print("\n✅ Resultados guardados en resultados_busqueda.txt")

if __name__ == "__main__":
    main()
