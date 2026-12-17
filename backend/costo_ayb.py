"""Food cost y Beverage cost de A&B, día a día, con las compras del mayor.

LO PIDIÓ EL OWNER (2026-12-16): «debemos hacer tabs separados para food cost y para
beverage cost. Así quiero la estructura del food cost: que se pueda revisar día a día las
compras, y después la vista principal». La estructura es la de su Excel «FOOD COST A&B»:
las categorías en filas, los días en columnas y abajo compras acumuladas, ingresos,
food cost diario y acumulado, y la variación contra el Budget.

DE DÓNDE SALE CADA COSA
  * Las compras: del mayor que se sube en FinPlan → Pre-Cierre → Auditoría del mayor
    (cada línea trae fecha, proveedor, artículo y monto). Nadie las anota a mano.
  * Los asientos (R. manual, ajustes de inventario, reclasificaciones) NO son compras:
    van aparte, para que el total cuadre con la contabilidad sin deformar un día.
  * El ingreso de cada día: del Daily Report.
  * La categoría: reglas por palabra del artículo, armadas con el «Mapping» de ese Excel
    y los artículos del mayor de ago–dic 2026. El mayor corta el nombre a 20 letras, así
    que no se puede buscar por nombre exacto. Lo que no calza cae en POR REVISAR, y la
    categoría de un artículo se puede corregir en pantalla (controles_fin_categoria).
"""
from __future__ import annotations

import calendar
import re
from datetime import date

import controles_fin as cf
import reloj

REVISAR = "POR REVISAR"

TIPOS = {
    "food": {"cuenta": "5101", "metrica": "food", "ingreso": "ingreso_food", "manual": "costo_food"},
    "bev": {"cuenta": "5150", "metrica": "beverage", "ingreso": "ingreso_bev", "manual": "costo_bev"},
    # Owner, 2026-12-16: «usá este mismo formato para el food cost de empleados, pero sin %».
    # La comida del personal no tiene ingreso contra qué dividir: se compara en plata.
    "emp": {"cuenta": "5420"},
}


def depto_de(tipo: str) -> str:
    return "0220" if tipo == "emp" else cf.DEPTO_AYB


# La primera regla que calza gana: el orden importa («SALSA PESCADO» no es pescado,
# «HONGO OSTRA» no es marisco, «PASTA CURRY» no es pasta).
_MATERIALES = (r"PLASTICO|\bPAPEL\b|TOALLA|\bFIBRA|ABRASIVO|ALAMBRINA|GUANTE|ENCENDEDOR|\bGAS\b|SOPLETE|ENVASE|"
               r"ENVOLTURA|BANDEJA|MANGA PASTELERA|\bFILTRO|ZIPLOC|SERVILLETA|DESECHABLE|REMOVEDOR|PAJILLA")
_PRODUCE = (r"AGUACATE|\bAJO\b|ALBAHACA|\bAPIO|ARANDANO|ARUGULA|AYOTE|BANANO|BERENJENA|BROCOLI|CAMOTE|CARAMBOLA|\bCAS\b|"
            r"CEBOLL|CHAYOTE|\bCHILE|COLIFLOR|CULANTRO|EDAMAME|ELOTE|ENELDO|ESPARRAGO|ESPINACA|FRESA|FRUTA|FRUTOS|"
            r"G[EI]NGIBRE|JENGIBRE|GUANABANA|HIERBA|HINOJO|HOJA DE PLATANO|HONGO|\bKALE|KIWI|LECHUGA|LIMON|MAIZ DULCE|"
            r"MALANGA|MANDARINA|MANGO|MANZANA|MARACUYA|MELOCOTON|MELON|MENTA|\bMORA\b|NAMPI|NARANJA|PALMITO|\bPAPA\b|"
            r"PAPAYA|PEJIBAYE|PEPINO|PEREJIL|\bPINA\b|PLATANO|RABAN|RADDICIO|REMOLACHA|REPOLLO|ROMERO|SANDIA|TAMARINDO|"
            r"TIQUI[SZ]QUE|TOMATE|TOMATILLO|TOMILLO|UCHUVA|VAINICA|YUCA|ZACATE|ZANAHORIA|ZUQUINI|ZUCCHINI|FRIJOL TIERNO")
REGLAS = {
    "food": [
        ("OTROS MATERIALES Y SUMINISTROS", _MATERIALES + r"|^VINO "),
        ("ACEITES Y CONDIMENTOS", r"BADIA|CANELA|CANELON|PIMIENTA|PAPRIK|PASTA (CURRY|MISO|DE WASABI)|WASABI|TAHINI|LAUREL|"
                                  r"HOJA DE LAU|OREGANO|CURCUMA|ACHIOTE|CHILE EN ESCAMAS|CURRY"),
        ("ABARROTES", r"SALSA|VINAGRE|ACEITE|ACEITUNA|ALCAPARRA|MOSTAZA|MAYONESA|MIEL|^AZUCAR|^SAL |SIROPE|HERSHEY|"
                      r"GLUCOSA|JUGO|JUMEX|ALMENDRA P|ALMENDRA E|SEMILLA|\bMANI\b|\bPASAS|CREMA COCO|^COCO |LECHE COCO MAMA|"
                      r"HASHBROWN|PAPAS MCCAIN|TOMATE PELADO|PASTA (DE )?TOMATE|PEPINILLO|HUMO LIQ|DULCE (ATADO|DE TAPA|MOLIDO)|"
                      r"TOFU|\bALGA|^BEBIDA|MAIZ DULCE TONOS|TONOS MAIZ|PETIT|CHIPOTLE|PARA SUSHI|LIZANO|LECHE DE AVENA"),
        ("LACTEOS", r"LECHE|QUESO|YOGUR|YOGHURT|CREMA|WHIP|NATILLA|MANTEQUILLA|MARGARINA|MOZZARELLA|CHEDDAR|RICOTTA|"
                    r"GRANA PADANO|HUEVO"),
        ("EMBUTIDOS", r"JAMON|CHORIZO|SALCHICH|TOCINO|PEPPERONI|SALAMI|PROSCIUTTO|MORTADELA"),
        ("CARNES BLANCAS", r"PECHUGA|\bPOLLO|MUSLO|\bPAVO"),
        ("FRUTAS Y VERDURAS", r"HONGO"),
        ("MARISCOS Y PESCADOS", r"FILETE?\b|CAMARON|PULPO|PARGO|ROBALO|PIANGUA|CALAMAR|MEJILLON|ALMEJA|\bOSTRA|\bATUN|SURIM|"
                                r"SIRIMI|SCALLOP|PESCADO|DORADO|CONGRIO|CORVINA|LANGOSTA|SALMON"),
        ("CARNES ROJAS", r"^RES |DE RES\b|SHORT RIB|BISTEC|CERDO|COSTILLA|LOMITO|CORDERO|TERNERA"),
        ("PRODUCTOS DE PASTELERIA", r"COBERTURA|LEVADURA|VAINOL|VAINILLA|CHOCO|COCOA|CACAO|COLORANTE|SPRINKLES|"
                                    r"HORNEAR|BICARBONATO|GALLETA"),
        ("GRANOS Y CEREALES", r"^LENTEJA|^GARBANZO"),      # «LENTEJA SECA DON PAN(CHO)» no es pan
        ("HARINAS Y PASTAS", r"HARINA|\bPASTAS?\b|FIDEO|UDON|TORTILLA|\bMASA\b|\bPAN\b|PANKO|PANCO|HOJALDRE|FETTUC"),
        ("GRANOS Y CEREALES", r"ARROZ|JA[SZ]MIN|FRIJOL (?!TIERNO)|QUINOA|MAI[ZC]ENA|FECULA|GRANOLA|CEREAL|PANCAKE|PANCA|"
                              r"KRUSTEL|LINAZA|PALOMITA"),
        ("FRUTAS Y VERDURAS", _PRODUCE),
    ],
    "bev": [
        ("OTROS MATERIALES Y SUMINISTROS", _MATERIALES),
        ("VINOS, CERVEZAS Y LICORES", r"^VINO |CERVEZA|\bRON\b|VODKA|GINEBRA|WHISK|TEQUILA|LICOR|CHAMP|PROSECCO|MEZCAL|CACIQUE"),
        ("CAFE Y TE", r"\bCAFE\b|BRITT|ESPRESSO|^TE |JAMAICA"),
        ("AGUAS, REFRESCOS Y JUGOS", r"\bAGUA\b|REFRESCO|\bSODA\b|COCA COLA|JUGO|JUMEX|GINGER"),
        ("SIROPES Y ENDULZANTES", r"^AZUCAR|SIROPE|MIEL|COCOA|HERSHEY|DULCE DE TAPA"),
        ("LACTEOS Y BEBIDAS VEGETALES", r"LECHE|^BEBIDA|CREMA"),
        ("ABARROTES", r"\bSAL REF|CHILE EN POLVO|ACEITUNA|\bMANI\b|SEMILLA|SALSA"),
        ("FRUTAS Y HIERBAS", _PRODUCE),
    ],
}
# La comida de empleados: primero lo que NO es comida y las bebidas y snacks («AXION LIMON»
# no es fruta, «REF FANTA NARANJA» tampoco), y después las mismas reglas de la cocina.
REGLAS["emp"] = [
    ("LIMPIEZA Y SUMINISTROS", _MATERIALES + r"|LAVAPLATO|\bAXION|JABON|DETERGEN|\bPANOS?\b|SCOTCH|\bBALDE|LAVAR|CREMERA|\bBOLSA"),
    ("BEBIDAS", r"^CAFE |JAMAICA|^REF |REFRESCO|^FRES |^BEB |DEL VALLE|^AGUA |HIELO|SIROPE|\bJUGO"),
    ("SNACKS Y GALLETAS", r"SNACK|GALLETA|GALLITO|POZUELO|QUEQUE"),
    ("CARNES ROJAS", r"CHULETA"),
    ("ABARROTES", r"HELLMANN|\bCHIA\b"),
    ("ACEITES Y CONDIMENTOS", r"SAZONADOR"),
    ("LACTEOS", r"YOGUSRT"),
    ("HARINAS Y PASTAS", r"EMPANIZADOR|^TORT |WRAPS"),
    ("GRANOS Y CEREALES", r"AVENA EN HOJ|AVENA MR|^FRIJOLES|GALLO PINTO"),
    ("FRUTAS Y VERDURAS", r"^PAPAS X KILO"),
] + [x for x in REGLAS["food"] if x[0] not in ("OTROS MATERIALES Y SUMINISTROS", "PRODUCTOS DE PASTELERIA")]
_REGLAS = {t: [(c, re.compile(r)) for c, r in rs] for t, rs in REGLAS.items()}
CATEGORIAS = {t: sorted({c for c, _ in rs}) + [REVISAR] for t, rs in REGLAS.items()}

_ASIENTO = re.compile(r"AJUSTE|RECLAS|REGISTRO DE|INVENTARIO")


def categoria_de(articulo: str, tipo: str, corregidas: dict | None = None) -> str:
    a = cf._norm(articulo)
    if corregidas and a in corregidas:
        return corregidas[a]
    return next((c for c, r in _REGLAS[tipo] if r.search(a)), REVISAR)


def es_asiento(fila: dict) -> bool:
    """Un ajuste contable, no una compra («R. manual», «REGISTRO DE AJUSTES DE CIERRE»…)."""
    return (cf._norm(fila.get("articulo")).replace(" ", "").startswith("R.MANUAL")
            or bool(_ASIENTO.search(cf._norm(fila.get("detalle")))))


def categorias_corregidas(conn, tipo: str) -> dict:
    return {f["articulo"]: f["categoria"] for f in conn.execute(
        "SELECT articulo, categoria FROM controles_fin_categoria WHERE tipo = ?", (tipo,))}


def corregir_categoria(conn, tipo: str, articulo: str, categoria: str, quien: str) -> None:
    """Vale para todas las compras de ese artículo, las de antes y las que vengan."""
    a = cf._norm(articulo)
    if tipo not in TIPOS or not a or categoria not in CATEGORIAS[tipo]:
        raise ValueError("Artículo o categoría inválidos.")
    if categoria_de(a, tipo) == categoria:      # lo mismo que dice la regla: no hay nada que corregir
        conn.execute("DELETE FROM controles_fin_categoria WHERE tipo = ? AND articulo = ?", (tipo, a))
    else:
        conn.execute("INSERT OR REPLACE INTO controles_fin_categoria (tipo, articulo, categoria, actualizado_por, actualizado_en) "
                     "VALUES (?, ?, ?, ?, ?)", (tipo, a, categoria, quien, reloj.ahora().isoformat(timespec="seconds")))
    conn.commit()


def guardar_nota(conn, fecha: str, nota: str, quien: str, tipo: str = "food") -> None:
    """Solo la nota del día: los costos que se hayan anotado a mano no se tocan.

    Food y Beverage comparten la nota (es el mismo día del restaurante); la comida de
    empleados lleva la suya."""
    date.fromisoformat(fecha)
    if tipo == "emp":
        conn.execute("INSERT OR REPLACE INTO controles_fin_nota_dia (tipo, fecha, nota, actualizado_por, actualizado_en) "
                     "VALUES (?, ?, ?, ?, datetime('now'))", (tipo, fecha, (nota or "").strip()[:300], quien))
        conn.commit()
        return
    conn.execute(
        "INSERT INTO controles_fin_costo_ayb (fecha, nota, actualizado_por, actualizado_en) VALUES (?, ?, ?, datetime('now')) "
        "ON CONFLICT(fecha) DO UPDATE SET nota = excluded.nota, actualizado_por = excluded.actualizado_por, "
        "actualizado_en = excluded.actualizado_en", (fecha, (nota or "").strip()[:300], quien))
    conn.commit()


def _dia(fila: dict, anio: int, mes: int) -> int:
    """El día del mes de la compra. El mayor la trae «dd/mm/aa»; una factura con fecha de
    otro mes (contabilizada en este) va al primer o al último día, para no perderla."""
    ultimo = calendar.monthrange(anio, mes)[1]
    try:
        d, m, a = (int(x) for x in str(fila.get("fecha")).split("/"))
        f = date(2000 + a if a < 100 else a, m, d)
    except (ValueError, TypeError):
        return ultimo
    return 1 if f < date(anio, mes, 1) else ultimo if f > date(anio, mes, ultimo) else f.day


def _div(a, b):
    return round(a / b, 4) if b and b > 0.005 else None


def _dias_sin_ingreso(conn, anio: int, mes: int, tipo: str) -> dict:
    """Los días de un mes que no se divide por ningún ingreso (la comida de empleados)."""
    notas = {f["fecha"]: f["nota"] for f in conn.execute(
        "SELECT fecha, nota FROM controles_fin_nota_dia WHERE tipo = ?", (tipo,))}
    hoy = reloj.hoy()
    dias = [date(anio, mes, d + 1) for d in range(calendar.monthrange(anio, mes)[1])]
    return {"daily_ops_caido": False, "dias": [
        {"fecha": d.isoformat(), "futuro": d > hoy, "cargado": True, "comps_hab": 0, "nota": notas.get(d.isoformat()) or ""} for d in dias]}


def mes_de_costo(conn, anio: int, mes: int, tipo: str) -> dict:
    """Todo el mes de Food cost («food»), Beverage cost («bev») o la comida de empleados
    («emp»): compras y vista principal."""
    t = TIPOS[tipo]
    dept = depto_de(tipo)
    con_pct = "ingreso" in t
    # el ingreso de cada día, del Daily Report
    base = cf.costos_ayb(conn, anio, mes) if con_pct else _dias_sin_ingreso(conn, anio, mes, tipo)
    g = cf.gasto_de_cuenta(anio, dept, t["cuenta"], mes, mes)
    corregidas = categorias_corregidas(conn, tipo)
    nd = len(base["dias"])

    compras, asientos = [], []
    for f in g.get("filas") or []:
        fila = {"proveedor": f.get("proveedor") or "", "articulo": f.get("articulo") or "", "fecha": f.get("fecha") or "",
                "documento": f.get("documento") or "", "asiento": f.get("asiento") or "", "monto": round(f.get("monto") or 0, 2)}
        if es_asiento(f):
            asientos.append({**fila, "detalle": f.get("detalle") or ""})
        else:
            compras.append({**fila, "dia": _dia(f, anio, mes), "categoria": categoria_de(fila["articulo"], tipo, corregidas),
                            "corregida": cf._norm(fila["articulo"]) in corregidas})

    por_cat: dict[str, list[float]] = {}
    for c in compras:
        por_cat.setdefault(c["categoria"], [0.0] * nd)[c["dia"] - 1] += c["monto"]
    total = sum(c["monto"] for c in compras)
    categorias = [{"nombre": k, "dias": [round(x, 2) for x in v], "total": round(sum(v), 2), "pct": _div(sum(v), total)}
                  for k, v in por_cat.items()]
    categorias.sort(key=lambda x: (x["nombre"] == REVISAR, -x["total"]))

    # Hasta qué día hay compras. Un mes ya pasado se mira entero; en el mes en curso, los
    # días después de la última compra subida no tienen costo TODAVÍA: con el ingreso
    # corriendo y el costo quieto, el % acumulado bajaría solo y mentiría.
    hoy = reloj.hoy()
    en_curso = (anio, mes) == (hoy.year, hoy.month)
    corte = (max((c["dia"] for c in compras), default=0) if en_curso else nd) if compras else 0

    i = mes - 1
    detalle = cf.finplan(f"/control-budget-servicio/{anio}/dept/{dept}/")
    met = next((m for m in detalle.get("metricas") or [] if str(m.get("nombre", "")).lower().startswith(t["metrica"])), None) if con_pct else None
    budget = _div(met["costo_presupuesto"][i], met["ingreso_presupuesto"][i]) if met else None
    # El % oficial, el mismo del Resumen: costo e ingreso del Pre-Cierre (o del mes cerrado).
    # No sale igual que el de las compras: lleva los ajustes, y el ingreso contable no es
    # exactamente el del Daily Report.
    costo_cont = (met["costo_real"][i] if met else 0) or 0
    ingreso_cont = (met["ingreso_real"][i] if met else 0) or 0
    plata = {}
    if not con_pct:
        # En plata y con TODO el costo de ventas del departamento: el Budget de la cafetería
        # está en la 5700 y lo real, desde setiembre, en la 5420. Solo la 5420 daría Budget 0.
        costo = [c for c in detalle.get("cuentas") or [] if str(c.get("cuenta", ""))[:1] == "5"]
        mes_de = lambda campo: round(sum((c.get(campo) or [0] * 12)[i] or 0 for c in costo), 2)
        costo_cont = mes_de("gastado")
        pl = cf.plantilla_hotel(anio)
        fte_b, fte_r = pl["fte_budget"][i], pl["fte_real"][i]
        gente = fte_r if fte_r is not None else pl["sdg_activos"]
        bud = mes_de("presupuesto")
        # Owner, 2026-12-16: «un valor teórico de costo por empleado» = lo que el Budget
        # prevé por persona. Por la gente que hay, es lo que debería costar el mes.
        plata = {"budget_usd": bud, "forecast_usd": mes_de("forecast"), "fte_budget": fte_b, "gente": gente,
                 "gente_aprox": fte_r is None, "teorico": round(bud / fte_b, 2) if fte_b and bud > 0.005 else None}

    dias, ac, ai = [], 0.0, 0.0
    for k, b in enumerate(base["dias"]):
        comprado = round(sum(v[k] for v in por_cat.values()), 2)
        ingreso = b[t["ingreso"]] if con_pct else 0
        ac += comprado
        ai += ingreso
        con = k + 1 <= corte
        pct, acum_pct = (_div(comprado, ingreso), _div(ac, ai)) if con else (None, None)
        dias.append({
            "fecha": b["fecha"], "futuro": b["futuro"], "cargado": b["cargado"], "con_costo": con,
            "compras": comprado, "acum_compras": round(ac, 2), "ingreso": round(ingreso, 2), "acum_ingreso": round(ai, 2),
            "pct": pct, "acum_pct": acum_pct,
            "var": round(budget - pct, 4) if budget is not None and pct is not None else None,
            "acum_var": round(budget - acum_pct, 4) if budget is not None and acum_pct is not None else None,
            "comps_hab": b["comps_hab"], "nota": b["nota"], "manual": b[t["manual"]] if con_pct else None,
        })
    ult = dias[corte - 1] if corte else None
    ajustes = round(sum(a["monto"] for a in asientos), 2)
    ingreso_mes = dias[-1]["acum_ingreso"] if dias else 0
    return {
        **plata, "con_pct": con_pct,
        "anio": anio, "mes": mes, "tipo": tipo, "cuenta": t["cuenta"], "con_mayor": mes in (g.get("meses_con_mayor") or []),
        "recortado": bool(g.get("recortado")), "daily_ops_caido": base["daily_ops_caido"],
        "corte": corte, "en_curso": en_curso, "budget": budget, "dias": dias, "categorias": categorias,
        "opciones": CATEGORIAS[tipo], "compras": compras, "asientos": asientos,
        "total_compras": round(total, 2), "total_asientos": ajustes, "total_contable": round(g.get("total") or 0, 2),
        "ingreso_mes": round(ingreso_mes, 2), "ingreso_corte": ult["acum_ingreso"] if ult else 0,
        "pct": ult["acum_pct"] if ult else None,
        "costo_contable": round(costo_cont, 2), "ingreso_contable": round(ingreso_cont, 2),
        "pct_contable": _div(costo_cont, ingreso_cont),
    }
