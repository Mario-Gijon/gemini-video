"""Shared interface messages and usage formatting."""

ERRORS = {
    "client_configuration": "No se pudo cargar la configuración de acceso.",
    "access_rejected": "Gemini rechazó el acceso. Revisa la clave y los permisos del proyecto.",
    "invalid_options": "Las opciones seleccionadas no son válidas.",
    "invalid_input": "Escribe una instrucción y comprueba el vídeo si lo has añadido.",
    "upload_failed": "No se pudo subir el vídeo.",
    "invalid_upload": "La subida devolvió una respuesta inesperada.",
    "processing_failed": "No se pudo consultar el procesamiento.",
    "file_processing_failed": "El servicio no pudo procesar el vídeo.",
    "processing_timeout": "Se agotó el tiempo de procesamiento.",
    "invalid_active_file": "El archivo procesado no es válido.",
    "generation_failed": "No se pudo generar la respuesta. Puedes volver a intentarlo manualmente.",
    "invalid_key": "Gemini rechazó la clave. Revisa la clave en Ajustes de acceso.",
    "authentication": "Gemini requiere una credencial válida. Revisa la clave del proyecto.",
    "permission": "Acceso denegado. Revisa los permisos y las restricciones del proyecto.",
    "bad_request": "Gemini rechazó la solicitud. Revisa las opciones y la compatibilidad del modelo.",
    "not_found": "Recurso no encontrado. Revisa el modelo y el acceso del proyecto.",
    "quota": "Se alcanzó una cuota. Revisa las cuotas del proyecto antes de reintentar.",
    "rate_limit": "Se limitó la frecuencia de solicitudes. Espera antes de reintentar.",
    "resource_exhausted": "Se agotaron recursos o cuota. Revisa las cuotas y espera antes de reintentar.",
    "unavailable": "El servicio está temporalmente indisponible. Inténtalo más tarde.",
    "overload": "El servicio indica sobrecarga. Inténtalo más tarde.",
    "service": "El servicio devolvió un error temporal. Inténtalo más tarde.",
    "timeout": "Se agotó el tiempo de espera. Revisa la conexión y vuelve a intentarlo.",
    "transport": "Falló la conexión. Revisa la red y vuelve a intentarlo.",
    "response": "La respuesta recibida no se pudo interpretar. Vuelve a intentarlo si persiste.",

}
STAGE_LABELS = {"upload": "Subida", "processing": "Procesamiento",
                "generation": "Generación", "response": "Respuesta"}


def error_message(error):
    code = error[0]
    message = ERRORS.get(code, "No se pudo completar el análisis.")
    stage = getattr(error, "stage", None)
    if stage in STAGE_LABELS:
        return f"{STAGE_LABELS[stage]} · {message} [{code}]"
    return message


REASONS = {
    "No verified text-only tariff and usage contract is available.": "No hay una tarifa y un criterio de consumo verificados para texto solo.",
    "No matching tariff for the effective model and tier.": "No hay tarifa para el modelo y nivel efectivos.",
    "Output and thinking counts are both required for the combined output estimate.": "Faltan los tokens de salida o de pensamiento.",
    "Agentic or automatic input, tool and cache partitions cannot be reconciled safely.": "No se puede separar con seguridad la entrada, las herramientas y la caché en este modo.",
    "Unknown processing mode.": "Modo de procesamiento desconocido.",
    "A complete input/cache partition with zero tool tokens is unavailable.": "Faltan datos suficientes para separar entrada y caché sin herramientas.",
    "Cached tokens exceed the reported prompt partition.": "La caché supera la entrada declarada.",
    "Reported total is smaller than output and thinking.": "El total declarado es inferior a la salida y el pensamiento.",
    "Reported total does not match the known token partition.": "El total declarado no coincide con los componentes conocidos.",
}


def format_metrics(result):
    usage = result.usage
    def number(key):
        value = usage.get(key)
        return str(value) if value is not None else "Sin dato"
    lines = ([f"Proyecto · {result.project_label}"] if result.project_label is not None else []) + [f"Modelo · {result.options.model}", f"Total · {number('total_token_count')}",
             f"Entrada · {number('prompt_token_count')}",
             f"Caché · {number('cached_content_token_count')}",
             f"Herramientas · {number('tool_use_prompt_token_count')}",
             f"Pensamiento · {number('thoughts_token_count')}",
             f"Salida · {number('candidates_token_count')}",
             f"Tiempo total · {result.total_seconds:.2f} s"]
    if result.input_type == "text":
        lines.append("Subida y procesamiento · No aplicables")
    else:
        lines.extend([f"Subida · {result.upload_seconds:.2f} s",
                      f"Procesamiento · {result.processing_seconds:.2f} s"])
    lines.append(f"Generación · {result.generation_seconds:.2f} s")
    estimate = result.estimate.as_dict()
    status = {"complete": "completa", "partial": "parcial", "unavailable": "no disponible"}[estimate["status"]]
    lines.append("Estimación " + status + (f" · {estimate['estimated_usd']} USD" if estimate["estimated_usd"] is not None else ""))
    lines.extend(REASONS.get(r, "Datos insuficientes para la estimación.") for r in estimate["reasons"])
    lines.append("Cargo real sin verificar.")
    if result.input_type == "video" and estimate["tariff"]:
        tariff = estimate["tariff"]
        lines.extend([f"Tarifa Standard · {tariff['snapshot_date']}", tariff["source"]])
    return "\n".join(lines)
