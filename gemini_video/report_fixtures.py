"""Synthetic, offline examples for the H2 report viewer."""
from .report import semantic_dto


def fixture(kind):
    if kind not in ('clip', 'partidos', 'jugador'):
        raise ValueError('Invalid kind')
    names = {'clip': 'Secuencia de transición', 'partidos': 'Lectura del partido', 'jugador': 'Perfil observado'}
    section = {
        'id': 'example', 'kind': kind, 'source_text': '', 'partial': kind == 'jugador',
        'context': 'Ejemplo sintético · Datos inventados para explorar la interfaz.',
        'coverage': 'Fragmento seleccionado; las observaciones no representan el partido completo.',
        'teams': [{'id': 't1', 'name': 'Equipo Violeta'}, {'id': 't2', 'name': 'Equipo Marfil'}],
        'players': [{'id': 'p1', 'name': 'Alex Vega', 'jersey': 8, 'team_id': 't1', 'role': 'Centrocampista'},
                    {'id': 'p2', 'jersey': 11, 'team_id': 't1'}],
        'narrative': [{'text': names[kind] + ': el equipo progresa por dentro y busca el espacio a la espalda. La muestra es breve y solo describe acciones visibles.'}],
        'events': [
            {'id': 'e1', 'time_s': 12, 'type': 'Recuperación', 'description': 'Intercepción en campo propio.', 'team_id': 't1', 'participants': [{'player_id': 'p1'}]},
            {'id': 'e2', 'time_s': 24, 'type': 'Pase', 'description': 'Pase hacia el espacio por el carril central.', 'team_id': 't1', 'participants': [{'player_id': 'p1'}, {'player_id': 'p2'}]},
            {'id': 'e3', 'time_s': 39, 'type': 'Llegada', 'description': 'La jugada termina cerca del área; el desenlace no se ve.', 'team_id': 't1'}],
        'findings': [{'id': 'f1', 'text': 'La transición combina recuperación y pase vertical.', 'evidence_ids': ['e1', 'e2']}],
        'limitations': ['No se observa el desenlace de la última acción.']}
    if kind == 'jugador':
        section['attributes'] = [{'id': 'a1', 'name': 'Lectura del juego', 'assessment': 'Observación puntual', 'justification': 'Anticipa la línea de pase en la recuperación.', 'evidence_ids': ['e1']}]
    return semantic_dto({'version': 1, 'sections': [section]})
