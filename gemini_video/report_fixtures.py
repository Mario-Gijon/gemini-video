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
    if kind == 'clip':
        section['duration_s'] = 180
        section['players'] = [{'id': 'p%d' % i, 'name': 'Jugador sintético %d' % i,
                               'jersey': i if i <= 9 else i - 9,
                               'team_id': 't1' if i <= 9 else 't2'} for i in range(1, 19)]
        types = ('Pase', 'Recuperación', 'Conducción', 'Disparo', 'Intercepción')
        section['events'] = [dict(id='e%d' % i, time_s=round(i * 2.4, 1), type=types[i % len(types)],
                                  team_id='t1' if i % 2 else 't2',
                                  participants=[{'unknown': True}] if i % 7 == 0 else
                                  [{'player_id': 'p%d' % ((i % 9 + 1) if i % 2 else (i % 9 + 10))}],
                                  description='Acción sintética observada en el fragmento.') for i in range(1, 72)]
        section['narrative'] = [{'team_id': 't1', 'text': 'El equipo Violeta combina pases y recuperaciones en la muestra sintética.'},
                                {'team_id': 't2', 'text': 'El equipo Marfil también alterna acciones con y sin balón.'}]
        section['findings'] = [{'id': 'f1', 'text': 'Se observan acciones de ambos equipos.', 'evidence_ids': ['e1', 'e2']}]
        section['limitations'] = ['Ejemplo inventado; no representa un partido real.', 'Algunos participantes y el reloj de juego son desconocidos.']
    if kind == 'jugador':
        section['attributes'] = [{'id': 'a1', 'name': 'Lectura del juego', 'assessment': 'Observación puntual', 'justification': 'Anticipa la línea de pase en la recuperación.', 'evidence_ids': ['e1']}]
    return semantic_dto({'version': 1, 'sections': [section]})
