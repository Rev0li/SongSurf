"""
Historique des ajouts de l'utilisateur : liste, relance des échecs, effacement.
"""
from flask import Blueprint, jsonify, request

from auth.provider import auth_required, get_current_user
from core import queue
from core.queue import _duration, _enqueue_checked, _job_owner, _quota_error
from core.storage import _cookies_missing_response, _user_key
from routes.extension import start_queue_direct

history_bp = Blueprint('history', __name__)


def _ids(data: dict) -> list:
    return [i for i in (data.get('ids') or []) if isinstance(i, int)]


@history_bp.route('/api/history')
@auth_required
def history_list():
    return jsonify({'success': True, 'entries': queue.store.history_list(_user_key(get_current_user()))})


@history_bp.route('/api/history/delete', methods=['POST'])
@auth_required
def history_delete():
    """{ids: [...]} ou {all: true}."""
    data = request.get_json(silent=True) or {}
    ids  = None if data.get('all') is True else _ids(data)
    queue.store.history_delete(_user_key(get_current_user()), ids)
    return jsonify({'success': True})


@history_bp.route('/api/history/retry', methods=['POST'])
@auth_required
def history_retry():
    """Relance des échecs ({ids: [...]}). Les titres d'un même album repartent en un seul
    ajout. Un échec relancé quitte l'historique ; au premier refus (quota, file pleine)
    on s'arrête et le reste y demeure."""
    user = get_current_user()
    key  = _user_key(user)
    rows = queue.store.history_retries(key, _ids(request.get_json(silent=True) or {}))
    if not rows:
        return jsonify({'success': False, 'error': 'Rien à relancer.'}), 404
    if (resp := _cookies_missing_response(user)) is not None:
        return resp

    albums, links = {}, []
    for entry_id, retry in rows:
        if retry['kind'] == 'link':
            links.append((entry_id, retry))
        else:
            meta = retry['metadata']
            albums.setdefault((meta.get('album_artist') or meta.get('artist'), meta.get('album')), []).append((entry_id, retry))

    retried = 0
    for songs in albums.values():
        refused = _enqueue_checked(user, [{'url': r['url'], 'metadata': r['metadata'],
                                           'duration': _duration(r.get('duration')), 'hls': bool(r.get('hls')),
                                           **_job_owner(user)}
                                          for _, r in songs])
        if refused:
            return jsonify({**refused, 'retried': retried}), 429
        queue.store.history_delete(key, [i for i, _ in songs])
        retried += len(songs)
    for entry_id, r in links:
        if error := _quota_error(user):
            return jsonify({'success': False, 'error': error, 'code': 'daily_limit', 'retried': retried}), 429
        start_queue_direct(user, r['url'], r['url_mode'], r['override'])
        queue.store.history_delete(key, [entry_id])
        retried += 1
    return jsonify({'success': True, 'retried': retried})
