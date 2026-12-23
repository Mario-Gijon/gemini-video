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


def collective_clip_fixture():
    """Invented collective play with explicit possession and irregular key times."""
    d = advanced_clip_fixture()
    p = lambda x, y: {'x': x, 'y': y}
    d['metadata']['title'] = 'Secuencia colectiva sintética'
    d['players'].append({'id': 'pd', 'team_id': 'tb', 'jersey': 6})
    for key in ('ball_positions', 'spaces', 'tactical_structures', 'decisions',
                'causal_relations', 'suggested_visualizations'):
        d.pop(key, None)
    d['events'][0].update(time_s=4, end_s=5)
    d['events'][1].update(time_s=7)
    d['events'][1]['evidence_ids'] = ['evshot']
    d['passes'][0].update(start=p(30, 40), end=p(45, 40))
    d['shots'][0].update(origin=p(60, 35), destination=p(92, 40), flight_end_s=8,
                         evidence_ids=['evshot'])
    d['evidence'] = [
        {'id':'evdrive','start_s':0,'end_s':4,'observation':'Conducción visible.','basis':'observed'},
        {'id':'ev1','start_s':4,'end_s':5,'observation':'Pase y recepción visibles.',
         'basis':'observed','event_ids':['e1']},
        {'id':'evrecv','start_s':5,'end_s':7,'observation':'Control visible.','basis':'observed'},
        {'id':'evshot','start_s':7,'end_s':8,'observation':'Remate visible.',
         'basis':'observed','event_ids':['e2']}]
    d['possession_intervals'] = [
        {'id':'posA','start_s':0,'end_s':4,'team_id':'ta','player_id':'pa',
         'basis':'observed','evidence_ids':['evdrive']},
        {'id':'posB','start_s':5,'end_s':7,'team_id':'ta','player_id':'pb',
         'basis':'observed','evidence_ids':['evrecv']}]
    def move(ident, player, start, end, kind, action, a, b, points):
        return {'id':ident,'player_id':player,'start_s':start,'end_s':end,
                'kind':kind,'action':action,'basis':'estimated','start':p(*a),'end':p(*b),
                'waypoints':[{'time_s':t,'point':p(x,y)} for t,x,y in points]}
    d['movements'] = [
        move('drive','pa',0,4,'on_ball','dribble',(10,30),(30,40),[(2,20,30),(3,20,40)]),
        move('run','pb',0,5,'off_ball','run',(20,55),(45,40),[(2.5,32,55),(4,38,44)]),
        move('receive','pb',5,7,'on_ball','receive',(45,40),(60,35),[(6,55,38)]),
        move('conflictA','pd',9,11,'off_ball','turn',(50,50),(60,50),[(10,55,50)]),
        move('conflictB','pd',9,11,'off_ball','turn',(50,50),(60,50),[(10,55,60)])]
    d['movements'][0]['evidence_ids'] = ['evdrive']
    d['movements'][2]['evidence_ids'] = ['evrecv']
    d['player_snapshots'] = [
        {'id':'snapStart','time_s':0,'basis':'estimated','players':[
            {'player_id':'pa','point':p(10,30)}, {'player_id':'pb','point':p(20,55)},
            {'player_id':'pc','point':p(70,50)}]}]
    d['visibility_gaps'] = [
        {'id':'gapPlayer','start_s':6,'end_s':9,'subject':'player','player_id':'pc','basis':'observed'},
        {'id':'gapBall','start_s':9,'end_s':10,'subject':'ball','basis':'observed'}]
    return d


def tracking_clip_fixture():
    d = collective_clip_fixture()
    d['tracking_samples'] = [
        {'id':'trk0','time_s':0,'basis':'estimated','players':[
            {'player_id':'pa','point':{'x':10,'y':30}}, {'player_id':'pb','point':{'x':20,'y':55}}, {'player_id':'pd','point':{'x':54,'y':40}}], 'ball':{'x':10,'y':30},'carrier_id':'pa'},
        {'id':'trk1','time_s':1,'basis':'estimated','players':[
            {'player_id':'pa','point':{'x':16,'y':30}}, {'player_id':'pb','point':{'x':25,'y':54}}, {'player_id':'pd','point':{'x':50,'y':41}}], 'ball':{'x':16,'y':30},'carrier_id':'pa'},
        {'id':'trk2','time_s':2,'basis':'estimated','players':[], 'ball':None},
        {'id':'trk3','time_s':3,'basis':'estimated','players':[
            {'player_id':'pa','point':{'x':20,'y':40}}]}]
    return d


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
