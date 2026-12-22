"""Invented tactical data for offline validation and future Clips visualizations."""


def advanced_clip_fixture():
    p = lambda x, y: {'x': x, 'y': y}
    region = {'start': p(20, 20), 'end': p(60, 70)}
    observed = {'basis': 'observed'}
    return {
        'contract': 'gemini-video-clips', 'version': 1,
        'metadata': {'duration_s': 12, 'title': 'Secuencia sintética', 'coverage': 'Dos acciones inventadas.'},
        'coordinate_system': {'system': 'pitch_percent', 'origin': 'top_left', 'x_axis': 'right',
                              'y_axis': 'down', 'scale': 'assumed', 'length_m': 105, 'width_m': 68},
        'teams': [{'id': 'ta', 'name': 'Violeta', 'attack_direction': 'increasing_x'},
                  {'id': 'tb', 'name': 'Marfil', 'attack_direction': 'decreasing_x'}],
        'players': [{'id': 'pa', 'team_id': 'ta', 'jersey': 8},
                    {'id': 'pb', 'team_id': 'ta', 'jersey': 11},
                    {'id': 'pc', 'team_id': 'tb', 'jersey': 4}],
        'event_types': [{'id': 'pass_type', 'category': 'build_up', 'label': 'Pase'},
                        {'id': 'shot_type', 'category': 'finalization', 'label': 'Remate'}],
        'events': [{'id': 'e1', 'time_s': 2, 'end_s': 3, 'type_id': 'pass_type', 'team_id': 'ta',
                    'description': 'Pase interior visible.', 'location': p(25, 40), 'basis': 'observed',
                    'evidence_ids': ['ev1']},
                   {'id': 'e2', 'time_s': 7, 'type_id': 'shot_type', 'team_id': 'ta',
                    'description': 'Remate sintético.', 'basis': 'observed'}],
        'possession_intervals': [{'id': 'pos1', 'start_s': 1, 'end_s': 5, 'team_id': 'ta', **observed},
                                 {'id': 'pos2', 'start_s': 5, 'end_s': 6, 'team_id': None, 'basis': 'estimated'}],
        'ball_positions': [{'id': 'b1', 'time_s': 2, 'point': p(25, 40), 'team_id': 'ta', **observed},
                           {'id': 'b2', 'time_s': 3, 'point': p(48, 42), 'team_id': 'ta', 'basis': 'estimated'}],
        'player_snapshots': [{'id': 'snap1', 'time_s': 3, 'basis': 'estimated',
                              'players': [{'player_id': 'pa', 'point': p(25, 40)},
                                          {'player_id': 'pb', 'point': p(48, 42)},
                                          {'player_id': 'pc', 'point': p(52, 45)}]}],
        'passes': [{'id': 'pass1', 'event_id': 'e1', 'team_id': 'ta', 'from_player_id': 'pa',
                    'to_player_id': 'pb', 'start': p(25, 40), 'end': p(48, 42),
                    'outcome': 'successful', 'basis': 'estimated'}],
        'shots': [{'id': 'shot1', 'event_id': 'e2', 'team_id': 'ta', 'player_id': 'pb',
                   'origin': p(85, 45), 'result': 'fuera', 'basis': 'estimated'}],
        'movements': [{'id': 'move1', 'start_s': 1, 'end_s': 3, 'player_id': 'pb',
                       'kind': 'off_ball', 'start': p(35, 40), 'end': p(48, 42), 'basis': 'estimated'}],
        'spaces': [{'id': 'space1', 'start_s': 2, 'end_s': 4, 'region': region,
                    'kind': 'free', 'team_id': 'ta', 'basis': 'estimated'}],
        'tactical_structures': [{'id': 'shape1', 'start_s': 2, 'end_s': 4, 'team_id': 'ta',
                                 'groups': [{'label': 'Línea', 'player_ids': ['pa', 'pb']}],
                                 'label': 'Agrupación parcial', 'basis': 'interpreted'}],
        'decisions': [{'id': 'decision1', 'event_id': 'e1', 'player_id': 'pa',
                       'actual': 'Pase interior', 'alternative': 'Conservar el balón', 'basis': 'hypothetical'}],
        'causal_relations': [{'id': 'rel1', 'from_event_id': 'e1', 'to_event_id': 'e2',
                              'relation': 'El pase pudo facilitar el remate.', 'basis': 'interpreted'}],
        'evidence': [{'id': 'ev1', 'start_s': 2, 'end_s': 3, 'observation': 'El balón viaja por dentro.',
                      'event_ids': ['e1'], 'basis': 'observed'}],
        'suggested_visualizations': ['V01', 'V18'],
        'report_markdown': '## Lectura\n\nEl equipo progresa por dentro.',
        'custom_answer_markdown': 'El pase ofrece una opción interior.',
        'limitations': ['Posiciones aproximadas y muestra parcial.'],
    }


def advanced_clip_dto():
    """Validated offline DTO for the fixed, invented twelve-second sample."""
    import json
    from types import SimpleNamespace
    from .report import ingest_generated_result, semantic_dto
    result = SimpleNamespace(text=json.dumps(advanced_clip_fixture(), ensure_ascii=False),
                             partial=False, finish_reason='STOP')
    return semantic_dto(ingest_generated_result(result, 'clip', duration_s=12))


def advanced_clip_partial_dto(sparse=False):
    """Recover a synthetic truncated response through the same C0 reader."""
    import json
    from types import SimpleNamespace
    from .report import ingest_generated_result, semantic_dto
    if sparse:
        # The small forward-reference example used by the C0 recovery tests.
        raw = ('{"contract":"gemini-video-clips","version":1,"metadata":{"duration_s":12},'
               '"coordinate_system":null,"teams":[{"id":"ta","name":"A"}],'
               '"event_types":[{"id":"pass","category":"build_up","label":"Pase"}],'
               '"events":[{"id":"e","time_s":2,"type_id":"pass","description":"Visible",'
               '"basis":"observed","evidence_ids":["future"]},{"id":"next","time_s":')
    else:
        data = advanced_clip_fixture()
        evidence = data.pop('evidence')
        # Keep the complete evidence record and truncate the next array entry.
        raw = json.dumps(data, ensure_ascii=False)[:-1] + ', "evidence":[' + json.dumps(
            evidence[0], ensure_ascii=False) + ', {"id":'
    result = SimpleNamespace(text=raw, partial=True, finish_reason='MAX_TOKENS')
    return semantic_dto(ingest_generated_result(result, 'clip', duration_s=12))


def demo_clip_result(result):
    from dataclasses import replace
    import json
    return replace(result, text=json.dumps(advanced_clip_fixture(), ensure_ascii=False))
