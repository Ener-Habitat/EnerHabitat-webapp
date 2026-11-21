from htmltools.tags import footer
import plotly.express as px
import enerhabitat as eh
import pandas as pd

import os
import copy
from datetime import date

from shiny import App, ui, render, reactive
from shiny.types import SilentException
from shinywidgets import output_widget, render_widget

from utils.card import (
    init_sistemas,
    nuevo_sistema,
    side_card,
    sc_paneles,
    build_img_uri,
    PRECARGADOS_DIR,
    MAX_CAPAS,
    MAX_SC,
    meses,
    tilt,
    azimuth,
)
from utils.layout import seccion_contenido

from utils.extraer import get_git_info
from pathlib import Path

commit_hash, branch = get_git_info(short=True)
message_md = Path(__file__).parent / "message.md"
message_content = ui.markdown(message_md.read_text(encoding="utf-8"))
build_text = f"{commit_hash} ({branch})"

footer_tag = ui.tags.footer(
    ui.hr(),
    ui.tags.small(build_text),
    class_="container-fluid py-2 text-muted"
)

# Configuración de Ener-Habitat
eh.config.Nx = 200

# Versión por fecha de modificación: el navegador no reutiliza un CSS/JS viejo
def _v(nombre):
    return int((Path(__file__).parent / "www" / nombre).stat().st_mtime)


app_ui = ui.page_sidebar(
    ui.sidebar(side_card(), id="sidebar", width=400),
    ui.head_content(
        ui.tags.link(rel="stylesheet", href=f"styles.css?v={_v('styles.css')}"),
        ui.tags.link(rel="icon", type="image/png", href="favicon.png"),
        ui.tags.script(src=f"skeleton-plot.js?v={_v('skeleton-plot.js')}", defer=True),
    ),
    ui.modal(
        message_content,
        title="EnerHabitat V2.9.0",
        easy_close=True,
        footer=footer_tag,
    ),
    ui.div(
        ui.div(ui.output_text("contexto_resultados"), class_="eh-contexto"),
        ui.output_ui("aviso_cambios"),
        class_="eh-encabezado-contenido",
    ),
    # Cada bloque se muestra u oculta con su ojo (se resuelve en el navegador, ver seccion_contenido)
    seccion_contenido("ver_graficas", "Gráficas", ui.output_ui("ui_graficas_eh")),
    seccion_contenido("ver_metricas", "Métricas", ui.output_ui("ui_metricas")),
    seccion_contenido("ver_resultados", "Resultados", ui.output_ui("ui_dataframes")),
    title=ui.div(
        ui.tags.img(
            src=build_img_uri("icono-EnerHabitat.png"),
            alt="EnerHabitat",
            style="height: 40px;",
        ),
        ui.div(
            ui.div("EnerHabitat", class_="eh-brand-title"),
            ui.div("Evaluación térmica de sistemas constructivos · IER-UNAM", class_="eh-brand-sub"),
            class_="ms-2",
        ),
        class_="d-flex align-items-center",
    ),
    fillable=True,  # La página se ajusta a la ventana; sidebar y contenido se desplazan por dentro
    window_title="EnerHabitat",
)


def server(input, output, session):
    # Definición de variables "globales" para la app
    locacion = reactive.Value(None)
    locacion_archivo = reactive.Value(None)  # EPW con el que se creó `locacion`
    dia_promedio_dataframe = reactive.Value(pd.DataFrame())
    soluciones_dataframe = reactive.Value(pd.DataFrame())
    current_file = reactive.Value(None)

    aire_simulacion = reactive.Value(None)
    metricas = reactive.Value(pd.DataFrame())
    
    # Diccionario para datos de cada sistema constructivo
    sistemas = reactive.Value(init_sistemas())
    n_sistemas = reactive.Value(1)  # Cuántos sistemas se muestran (los demás quedan en reserva)
    sc_activo = reactive.Value("SC 1")  # Panel abierto del acordeón
    base_mostrada = reactive.Value(None)  # Ubicación y mes del día promedio visible
    config_simulada = reactive.Value(None)  # Configuración con la que se calcularon los resultados visibles
    """
    sc_id : {
        absortancia,
        capas_activas,
        capas: {capa_id: material, ancho}
        FD,
        FDsa,
        TR,
        ET
    }"""
    
    """
    ================================
           EnerHabitat paquete          
    ================================
    """
    # Día promedio inicial: solo en la primera carga. Después, cambiar el EPW o el mes solo avisa
    # (aviso_cambios) y se aplica al pulsar Calcular
    @reactive.Effect
    def update_meanDay():
        file = current_file.get()
        if file is not None:
            with reactive.isolate():
                if locacion.get() is not None:
                    return
                mes = input.mes()
                ubicacion = nombre_ubicacion()
                archivo = input.selector_archivo()
            current_location = eh.Location(epw_file=file)
            df = current_location.meanDay(month=mes)
            locacion.set(current_location)
            locacion_archivo.set(file)
            dia_promedio_dataframe.set(df)
            base_mostrada.set({"ubicacion": ubicacion, "archivo": archivo, "mes": mes})

    # Resolver sistemas constructivos
    @reactive.Effect
    @reactive.event(input.resolver_sc) # Solo se ejecuta cuando se presiona el botón resolver_sc
    def calculate_solucion():
        # Este efecto puede correr antes que update_sistemas: se guardan primero las ediciones pendientes
        pendiente = sincronizar()
        if pendiente is not None:
            sistemas.set(pendiente)
        num_sc = n_sistemas()
        aire = bool(int(input.aire_acondicionado()))
        config = config_actual()
        config["estado"] = {"sistemas": copy.deepcopy(sistemas.get()), "n": num_sc}  # Para revertir
        
        cm_sistema = []
        cm_absortancia = []
        cm_FD = []
        cm_FDsa = []
        cm_TR = []
        cm_ET = []
        cm_Eenf = []
        cm_Ecal = []
        cm_Etotal = []
        cm_Timax = []
        cm_Timin = []

        with ui.Progress(min=1, max=num_sc * 2 + 2) as progreso:
            progreso.set(message="Calculando...", detail="Cargando datos", value=1)    
            
            # El EPW pudo cambiar desde el último cálculo: se carga aquí, no al seleccionarlo
            archivo_epw = current_file.get()
            if archivo_epw != locacion_archivo.get():
                locacion.set(eh.Location(epw_file=archivo_epw))
                locacion_archivo.set(archivo_epw)
            current_location = locacion.get()
            resultados_df = pd.DataFrame()
            
            # System.Tsa() usa el mes de la última llamada a meanDay
            dia_promedio = current_location.meanDay(month=input.mes())

            current_system = eh.System(location=current_location)
                     
            for sc_id in range(1, num_sc + 1):
                progreso.set(detail=f"Tsa Sistema Constructivo {sc_id}", value=progreso.value + 1)
                
                # Current values
                c_absortancia = float(input[f"absortancia_{sc_id}"]())
                c_tilt = float(input.tilt())
                c_azimuth = float(input.azimuth())
                
                # Sistema constructivo
                c_sistema_const = sistemaConstructivo(sc_id)
            
                # Actualizar current_system values
                current_system.tilt=c_tilt
                current_system.azimuth=c_azimuth
                current_system.absortance=c_absortancia
                current_system.layers=c_sistema_const
                
                # Current metrics
                cm_sistema.append(sistemaConstructivo_str(sc_id))
                cm_absortancia.append(c_absortancia)
                
                # Resolver para este sistema constructivo
                progreso.set(detail=f"Ti Sistema Constructivo {sc_id}", value=progreso.value + 1)
            
                # Solución y métricas dependiendo de AC
                if aire==True:
                    solve_df = current_system.solveAC()
                    Qcool = current_system.cooling_energy
                    Qheat = current_system.heating_energy
                    cm_Eenf.append(Qcool)
                    cm_Ecal.append(Qheat)
                    cm_Etotal.append(Qcool+Qheat)
                    cm_ET.append(None)
                else:
                    solve_df = current_system.solve()
                    cm_Eenf.append(None)
                    cm_Ecal.append(None)
                    cm_Etotal.append(None)
                    cm_ET.append(current_system.energy_transfer)

                Tsa_df = current_system.Tsa()
                # Crear subconjunto con Is, Tsa y Ti
                solve_df = Tsa_df[["Tsa"]].join(solve_df, how="right")

                # Calcular métricas
                deltaTi = solve_df.Ti.max() - solve_df.Ti.min()
                cm_Timax.append(solve_df.Ti.max())
                cm_Timin.append(solve_df.Ti.min())
                
                cm_FD.append(deltaTi/(Tsa_df.Ta.max() - Tsa_df.Ta.min()))
                cm_FDsa.append(deltaTi/(Tsa_df.Tsa.max() - Tsa_df.Tsa.min()))
                
                Tr_comp =(solve_df.Ti.idxmax() - Tsa_df.Ta.idxmax()).components
                cm_TR.append(f"{Tr_comp.hours:02}:{Tr_comp.minutes:02}")

                # Agregar info de Tsa solo la primera vez
                if sc_id == 1:
                    resultados_df = Tsa_df[["Tn", "DeltaTn", "Ta", "Ig", "Ib", "Id", "Is"]]

                # Agregar columnas con sufijo
                solve_df = solve_df.add_suffix(f"_{sc_id}")
                resultados_df = resultados_df.join(solve_df, how="right")
            
            met = {"SC\n[material : m]" : cm_sistema,
                    "a\n[-]": cm_absortancia,
                    "Eenf\n[Wh/m²]": cm_Eenf,
                    "Ecal\n[Wh/m²]": cm_Ecal,
                    "Etotal\n[Wh/m²]": cm_Etotal,
                    "Ti máx\n[°C]": cm_Timax,
                    "Ti mín\n[°C]": cm_Timin,
                    "FD\n[-]": cm_FD,
                    "FDsa\n[-]": cm_FDsa,
                    "TR\n[HH:MM]": cm_TR,
                    "ET\n[Wh/m²]": cm_ET
                    }
            metricas_df = pd.DataFrame(met).round(3)

            # Actualizar variables reactivas
            # Set data first, then UI state to avoid race conditions
            metricas.set(metricas_df)
            soluciones_dataframe.set(resultados_df)
            aire_simulacion.set(aire)
            dia_promedio_dataframe.set(dia_promedio)
            base_mostrada.set({k: config[k] for k in ("ubicacion", "archivo", "mes")})
            config_simulada.set(config)
            progreso.set(detail="Completo :D", value=progreso.value + 1)

    """
    ================================
          Funciones auxiliares          
    ================================
    """
    # Regresa lista de tuplas de SC para el sc_id
    def sistemaConstructivo(sc_id):
        capas = sistemas().get(sc_id)["capas"]
        capas_activas = sistemas().get(sc_id)["capas_activas"]
        return [
            (capas[capa_id]["material"], capas[capa_id]["ancho"])
            for capa_id in range(1, capas_activas + 1)
        ]

    def sistemaConstructivo_str(sc_id):
        capas = sistemas().get(sc_id)["capas"]
        capas_activas = sistemas().get(sc_id)["capas_activas"]
        aux = []
        for capa_id in range(1, capas_activas + 1):
            material = capas[capa_id]["material"]
            ancho = capas[capa_id]["ancho"]
            aux.append(f"{material} : {ancho}")
        return "\n".join(aux)
        
    # Configuración (ubicación, geometría, AC y sistemas) tal como la usaría una simulación ahora mismo
    def nombre_ubicacion():
        archivo = input.selector_archivo()
        if archivo == "upload":
            subido = input.epw_file()
            return subido[0]["name"] if subido else "EPW subido"
        return Path(archivo).stem.replace("precargado_", "")

    def config_actual():
        ubicacion = nombre_ubicacion()
        # La orientación solo importa en muros
        orientacion = input.azimuth() if input.tilt() == "90" else None
        return {
            "ubicacion": ubicacion,
            "archivo": input.selector_archivo(),
            "mes": input.mes(),
            "geometria": (input.tilt(), orientacion),
            "ac": input.aire_acondicionado() == "1",
            "sistemas": [
                (float(input[f"absortancia_{sc_id}"]()), sistemaConstructivo(sc_id))
                for sc_id in range(1, n_sistemas() + 1)
            ],
        }

    # Manejo de EPW's
    @reactive.Effect
    def epw_precargado():
        # Manejar selección de archivo precargado
        if input.selector_archivo().startswith("precargado_"):
            file_name = input.selector_archivo().replace("precargado_", "", 1)
            file_path = os.path.join(PRECARGADOS_DIR, file_name)
            current_file.set(file_path)

    # Manejar archivo subido
    @reactive.Effect
    def epw_upload():
        if input.selector_archivo() == "upload" and input.epw_file() is not None:
            file_info = input.epw_file()[0]
            current_file.set(file_info["datapath"])  

    # Sincronizar el diccionario de sistemas con los inputs de todos los sistemas.
    # Solo reacciona a los inputs: si leyera `sistemas` correría con valores viejos al eliminar un sistema.
    # Copia los valores de los inputs al diccionario; devuelve el diccionario actualizado (o None si no hubo cambios)
    def sincronizar():
        # isolate solo cubre sistemas y n_sistemas: los inputs sí deben registrarse como dependencias
        with reactive.isolate():
            current = sistemas.get().copy()
            num_sc = n_sistemas.get()
        updated = False

        # Se leen todos los inputs posibles (no solo los activos): un efecto solo depende de lo que leyó,
        # y si no, los inputs de sistemas o capas agregados después nunca lo dispararían
        for sc_id in range(1, MAX_SC + 1):
            sc = current[sc_id]
            sc_activo_ = sc_id <= num_sc

            for capa_id in range(1, MAX_CAPAS + 1):
                for campo in ("material", "ancho"):
                    try:
                        valor = input[f"{campo}_capa_{sc_id}_{capa_id}"]()
                    except SilentException:  # el input aún no llega del cliente
                        continue
                    if sc_activo_ and capa_id <= sc["capas_activas"] and valor != sc["capas"][capa_id][campo]:
                        sc["capas"][capa_id][campo] = valor
                        updated = True

            try:
                absortancia = input[f"absortancia_{sc_id}"]()
            except SilentException:
                continue
            if sc_activo_ and absortancia != sc["absortancia"]:
                sc["absortancia"] = absortancia
                updated = True

        return current if updated else None

    @reactive.Effect
    def update_sistemas():
        current = sincronizar()
        if current is not None:
            sistemas.set(current)

    # Recordar qué sistema está abierto para conservarlo cuando se redibuja el acordeón
    @reactive.Effect
    def _sc_activo():
        abierto = input.sc_abierto()
        if abierto:
            sc_activo.set(abierto[0])

    def agregar_capa(sc_id):
        current = sincronizar() or sistemas.get().copy()
        if current[sc_id]["capas_activas"] < MAX_CAPAS:
            current[sc_id]["capas_activas"] += 1
            sistemas.set(current)

    def quitar_capa(sc_id, capa_id):
        current = sincronizar() or sistemas.get().copy()
        sc = current[sc_id]
        activas = sc["capas_activas"]
        if activas <= 1 or capa_id > activas:
            return
        # Las capas siguientes suben un lugar y la última queda en blanco
        for i in range(capa_id, activas):
            sc["capas"][i] = sc["capas"][i + 1]
        sc["capas"][activas] = nuevo_sistema()["capas"][activas]
        sc["capas_activas"] = activas - 1
        sistemas.set(current)

    def quitar_sistema(sc_id):
        num_sc = n_sistemas.get()
        if num_sc <= 1:
            return
        # Primero se guardan las ediciones pendientes; luego los sistemas siguientes suben un lugar y el último queda en blanco
        current = sincronizar() or sistemas.get().copy()
        for i in range(sc_id, num_sc):
            current[i] = current[i + 1]
        current[num_sc] = nuevo_sistema()
        sistemas.set(current)
        n_sistemas.set(num_sc - 1)
        sc_activo.set("SC 1")

    # Botón de agregar capa, trash de cada capa y trash de sistema, por cada sistema posible
    for sc_id in range(1, MAX_SC + 1):

        @reactive.Effect
        @reactive.event(input[f"agregar_capa_{sc_id}"])
        def _agregar_capa(sc_id=sc_id):
            agregar_capa(sc_id)

        for capa_id in range(1, MAX_CAPAS + 1):

            @reactive.Effect
            @reactive.event(input[f"quitar_capa_{sc_id}_{capa_id}"])
            def _quitar_capa(sc_id=sc_id, capa_id=capa_id):
                quitar_capa(sc_id, capa_id)

        @reactive.Effect
        @reactive.event(input[f"quitar_sc_{sc_id}"])
        def _quitar_sc(sc_id=sc_id):
            quitar_sistema(sc_id)

    @reactive.Effect
    @reactive.event(input.agregar_sc)
    def _agregar_sc():
        num_sc = n_sistemas.get()
        if num_sc < MAX_SC:
            n_sistemas.set(num_sc + 1)
            sc_activo.set(f"SC {num_sc + 1}")

    """
    ********************************
            UI's y outputs          
    ********************************
    """

    # ui del contenedor de sistemas constructivos
    @output
    @render.ui
    def ui_sistemas():
        with reactive.isolate():
            abierto = sc_activo.get()

        return ui.accordion(
            *sc_paneles(n_sistemas(), sistemas.get()),
            id="sc_abierto",
            open=abierto,
            multiple=False,
        )

    @render.text
    def contador_sc():
        return f"{n_sistemas()} de {MAX_SC}"

    # ui de métricas
    @output
    @render.ui
    def ui_metricas():
        if soluciones_dataframe.get().empty:
            contenido = ui.div("Aún no hay métricas...", ui.br(), "Haz una simulación para empezar")
        else:
            contenido = ui.output_data_frame("metricas_table")
        return ui.div(contenido, class_="eh-resultados eh-metricas card")
    
    # ui para subir archivo
    @output
    @render.ui
    def ui_upload():
        if input.selector_archivo() == "upload":
            return ui.input_file("epw_file", label="", accept=[".epw"], multiple=False)
        return None
    
    @output
    @render.ui
    def ui_dataframes():
        if dia_promedio_dataframe.get().empty:
            return ui.div("Aún no hay datos para mostrar...", class_="eh-resultados card")
        else:
            if soluciones_dataframe.get().empty:
                tabla, descarga = "dia_df", "down_dia"
            else:
                tabla, descarga = "sol_df", "down_res"
            return ui.div(
                ui.div(
                    ui.download_button(
                        descarga,
                        "Descargar datos",
                        icon=ui.span(class_="eh-icono eh-descargar"),
                        class_="btn-outline-primary btn-sm",
                        width="auto",
                    ),
                    class_="eh-resultados-barra",
                ),
                ui.output_data_frame(tabla),
                class_="eh-resultados card",
            )
            
    # Título de la brújula: orientación elegida
    @output
    @render.ui
    def ui_orientacion():
        return ui.div(
            "Cara exterior hacia el ",
            ui.tags.strong(azimuth[input.azimuth()]),
            class_="eh-brujula-texto",
        )

    # Configuración de lo que se está viendo: la última simulación, o la selección actual si aún no hay
    @render.text
    def contexto_resultados():
        base = base_mostrada()
        if config_simulada() is None and base is not None:
            # Aún sin simular: solo se ve el día promedio de la ubicación y mes ya calculados
            return f"{base['ubicacion']} · {meses[base['mes']]} · Día promedio"
        config = config_simulada() or config_actual()
        tilt_sel, azimuth_sel = config["geometria"]
        elemento = tilt[tilt_sel]
        if azimuth_sel is not None:
            elemento += f" · {azimuth[azimuth_sel]}"
        ac = "Con AC" if config["ac"] else "Sin AC"
        texto = f"{config['ubicacion']} · {meses[config['mes']]} · {elemento} · {ac}"
        n = len(config["sistemas"])
        if config_simulada() is not None:
            texto += f" · {n} {'sistema' if n == 1 else 'sistemas'}"
        return texto

    # Avisa qué cambió respecto a lo que muestran gráficas, métricas y resultados
    @render.ui
    def aviso_cambios():
        simulada = config_simulada()
        actual = config_actual()
        cambios = []
        if simulada is None:
            base = base_mostrada()
            if base is None:
                return None
            simulada = {**base, "geometria": actual["geometria"], "ac": actual["ac"], "sistemas": actual["sistemas"]}

        if simulada["ubicacion"] != actual["ubicacion"]:
            cambios.append("ubicación")
        if simulada["mes"] != actual["mes"]:
            cambios.append("mes")
        if simulada["geometria"] != actual["geometria"]:
            cambios.append("elemento u orientación")
        if simulada["ac"] != actual["ac"]:
            cambios.append("aire acondicionado")
        if len(simulada["sistemas"]) != len(actual["sistemas"]):
            cambios.append("número de sistemas")
        for i, (viejo, nuevo) in enumerate(zip(simulada["sistemas"], actual["sistemas"]), 1):
            if viejo != nuevo:
                cambios.append(f"sistema {i}")

        if not cambios:
            return None
        negritas = []
        for c in cambios:
            negritas += [ui.tags.strong(c), ", "]
        return ui.div(
            "Cambios en ",
            *negritas[:-1],
            " - Los resultados pueden estar desactualizados, presiona Calcular o ",
            ui.input_action_link("revertir_cambios", "revierte los cambios"),
            class_="eh-aviso",
        )

    # Devuelve los controles a lo que muestran los resultados (última simulación o día promedio cargado)
    @reactive.Effect
    @reactive.event(input.revertir_cambios)
    def _revertir_cambios():
        config = config_simulada()
        base = config or base_mostrada()
        if base is None:
            return
        ui.update_select("selector_archivo", selected=base["archivo"])
        ui.update_radio_buttons("mes", selected=base["mes"])
        if config is not None:
            tilt_sel, azimuth_sel = config["geometria"]
            ui.update_radio_buttons("tilt", selected=tilt_sel)
            if azimuth_sel is not None:
                ui.update_radio_buttons("azimuth", selected=azimuth_sel)
            ui.update_radio_buttons("aire_acondicionado", selected="1" if config["ac"] else "0")
            sistemas.set(copy.deepcopy(config["estado"]["sistemas"]))
            n_sistemas.set(config["estado"]["n"])
            sc_activo.set("SC 1")

    @output
    @render.ui
    def ui_graficas_eh():
        aire = aire_simulacion.get()
        plot_title = "Energía" if aire else "Temperaturas"

        return [
            ui.card(ui.card_header(plot_title), output_widget("main_plot"), height="450px"),
            ui.card(ui.card_header("Irradiancia"), output_widget("irr_plot"), height="450px"),
        ]

    """
    ================================
        DataFrames (Data Grids)          
    ================================
    """
    
    @render.data_frame
    def metricas_table():
        current =  metricas.get().copy()
        aire = aire_simulacion.get()
        
        if aire==True:
            display_metricas_df = current[["SC\n[material : m]" ,"a\n[-]", "Eenf\n[Wh/m²]", "Ecal\n[Wh/m²]", "Etotal\n[Wh/m²]"]]
                    
        else:
            display_metricas_df = current[["SC\n[material : m]","a\n[-]","Ti máx\n[°C]","Ti mín\n[°C]","FD\n[-]","FDsa\n[-]","TR\n[HH:MM]","ET\n[Wh/m²]"]]
            
        return render.DataTable(display_metricas_df, width="100%", height="auto")
    
    # DataGrid del día promedio
    @render.data_frame
    def dia_df():
        datos = dia_promedio_dataframe.get().copy()
        if not datos.empty:
            show_datos = datos[['Tn', 'DeltaTn', 'Ta', 'Ig', 'Ib', 'Id']].round(2)
            show_datos.insert(0, "Time", show_datos.index)
            return render.DataGrid(
                data=show_datos, width="100%", summary="Viendo filas {start} a {end} de {total}"
            )

    # DataGrid de la Tsa y Ti
    @render.data_frame
    def sol_df():
        datos = soluciones_dataframe.get().copy()
        if not datos.empty:
            datos = datos.round(2)
            datos.insert(0, "Time", datos.index)
            return render.DataGrid(
                data=datos, width="100%", summary="Viendo filas {start} a {end} de {total}"
            )
        else:
            return None


    """
    ================================
            Gráficas (Plotly)
    ================================
    """
    # Main plot - handles both Energia (with AC) and Temperatura (without AC)
    @render_widget
    def main_plot():
        # Get current state
        current_aire = aire_simulacion.get()
        sol_data = soluciones_dataframe.get()
        dia_data = dia_promedio_dataframe.get()

        if current_aire:
            # Energia plot (Con AC)
            display_data = metricas.get().copy()

            # Defensive check: only render if we have AC data
            if display_data.empty:
                return None

            # Check that required columns exist
            required_cols = ["Eenf\n[Wh/m²]", "Ecal\n[Wh/m²]", "Etotal\n[Wh/m²]"]
            if not all(col in display_data.columns for col in required_cols):
                return None

            display_data.insert(0, "Sistema", [f"Sistema {i + 1}" for i in display_data.index])
            display_data.rename(inplace=True, columns={"Eenf\n[Wh/m²]" : "Eenf", "Ecal\n[Wh/m²]" : "Ecal", "Etotal\n[Wh/m²]" : "Etotal"})
            totales = display_data[["Sistema", "Etotal"]]
            display_data = display_data.melt(id_vars=["Sistema", "Etotal"], value_vars=["Eenf", "Ecal"], var_name="tipo", value_name="value")
            display_data["tipo"] = display_data["tipo"].map({"Eenf": "Enfriamiento", "Ecal": "Calefacción"})

            solucion_plot = px.bar(display_data,
                                x="Sistema",
                                y="value",
                                color="tipo",
                                color_discrete_map={"Enfriamiento": "#1d4e89", "Calefacción": "#c14110"},
                                labels={"tipo" : "", "value" : "Energía [Wh/m²]"},
                                barmode="stack",
                                custom_data=["Etotal"],
                            )
            solucion_plot.update_traces(
                texttemplate="%{y:.0f}",
                textposition="inside",
                hovertemplate="%{x} · %{fullData.name}: %{y:.1f} Wh/m²<br>Total: %{customdata[0]:.1f} Wh/m²<extra></extra>",
            )
            # Los ceros (p. ej. sin calefacción) no llevan etiqueta
            for traza in solucion_plot.data:
                traza.text = ["" if v == 0 else f"{v:.0f}" for v in traza.y]
                traza.texttemplate = "%{text}"
            # Total sobre cada barra
            solucion_plot.add_scatter(
                x=totales["Sistema"], y=totales["Etotal"], mode="text",
                text=[f"{v:.0f}" for v in totales["Etotal"]], textposition="top center",
                textfont=dict(size=14), showlegend=False, hoverinfo="skip",
            )
            solucion_plot.update_layout(
                template="plotly_white",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(type="category", title=None),
                bargap=0.4,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=None),
            )
            return solucion_plot

        else:
            # Temperatura plot (Sin AC)
            if dia_data.empty:
                return None

            if sol_data.empty:
                # Gráfica de día promedio
                display_data = dia_data.copy()[::60]  # Cada segundo

                solucion_plot = px.scatter(
                    data_frame=display_data,
                    x=display_data.index,
                    y=["Ta"],
                    labels={"index": "Hora", "value": "°C", "variable": "Temperatura"},
                )
            else:
                display_data = sol_data.copy()
                columnas = []
                for i in display_data.columns[1:]:
                    if i.startswith("T") and i != "Tn":
                        columnas.append(i)

                # Limpieza de Tsa
                if not input.mostrar_Tsa():
                    for i in columnas:
                        if i.startswith("Tsa"):
                            columnas.remove(i)

                solucion_plot = px.scatter(
                    data_frame=display_data,
                    x=display_data.index,
                    y=columnas,
                    labels={"index": "Hora", "value": "Temperatura [°C]", "variable": "Temperatura"},
                )

            # Franja horizontal
            solucion_plot.add_hrect(
                y0=display_data["Tn"].mean() - display_data["DeltaTn"].mean(),
                y1=display_data["Tn"].mean() + display_data["DeltaTn"].mean(),
                fillcolor="lime",
                opacity=0.3,
                line_width=0,
            )
            return solucion_plot

    # Irradiancia
    @render_widget
    def irr_plot():
        sol_data = soluciones_dataframe.get()
        dia_data = dia_promedio_dataframe.get()

        if dia_data.empty:
            return None

        if sol_data.empty:
            # Gráfica solo con día promedio
            display_data = dia_data.copy()[::60]  # Cada segundo
            solucion_plot = px.scatter(
                data_frame=display_data,
                x=display_data.index,
                y=["Ig", "Ib", "Id"],
                labels={"index": "Hora", "value": "Irradiancia [W/m²]", "variable": "Irradiancia"},
            )

        else:
            display_data = sol_data.copy()

            columnas = []
            for i in display_data.columns[1:]:
                if i.startswith("I"):
                    columnas.append(i)
            solucion_plot = px.scatter(
                data_frame=display_data,
                x=display_data.index,
                y=columnas,
                labels={"index": "Hora", "value": "W/m²", "variable": "Irradiancia"},
            )

        return solucion_plot


    """
    ================================
                Descargas          
    ================================
    """
    @render.download(
        filename=lambda: f"enerhabitat-meanday-{date.today().isoformat()}.csv"
    )
    def down_dia():
        down_data = dia_promedio_dataframe.get().copy()
        if down_data is None or down_data.empty:
            return
        down_data = down_data.round(1)
        down_data.insert(0, "Time", down_data.index)
        csv_bytes = down_data.to_csv(index=False).encode("utf-8-sig")
        yield csv_bytes

    @render.download(filename=lambda: f"enerhabitat-{date.today().isoformat()}.csv")
    def down_res():
        down_data = soluciones_dataframe.get().copy()
        if down_data is None or down_data.empty:
            return
        down_data = down_data.round(1)
        down_data.insert(0, "Time", down_data.index)
        csv_bytes = down_data.to_csv(index=False).encode("utf-8-sig")
        yield csv_bytes

app = App(app_ui, server, static_assets=Path(__file__).parent / "www")
