"""V7.7 - Protected deactivation/reactivation API for fictional test users."""

import logging
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v76 as v76
from sprint342 import server_staging_v69 as v69
from sprint342.user_management_service import UserManagementForbidden
from sprint342.user_management_deactivate_v68 import UserManagementDeactivateV68
from sprint342.user_management_deactivate_v67 import (
    UserDeactivationError, UserDeactivationNotFound,
)
from sprint342.user_management_reactivate_v68 import (
    UserManagementReactivateV68, UserReactivationError, UserReactivationNotFound,
)


DEACTIVATE_PATH = '/api/v1/users/deactivate'
REACTIVATE_PATH = '/api/v1/users/reactivate'


class Handler(v76.Handler):

    def do_POST(self):
        path = urlsplit(self.path).path
        if path in (DEACTIVATE_PATH, REACTIVATE_PATH):
            return self.handle_user_status(path == REACTIVATE_PATH)
        return super().do_POST()

    def handle_user_status(self, reactivate):
        def error(status, message, code):
            return self.send_json(status, {
                'status': 'error', 'message': message, 'code': code,
            })

        token = self.bearer()
        if not token:
            return error(401, 'Unauthorized', 'unauthorized')
        try:
            auth = v69.authentication_service()
            actor = auth.authenticate(token)
            if actor is None:
                return error(401, 'Unauthorized', 'unauthorized')
            if not auth.has_permission(actor['id'], 'users.manage'):
                return error(403, 'Forbidden', 'forbidden')

            data = self.read_json_object()
            if data is None:
                return
            if set(data) != {'user_id'}:
                return error(400, 'Invalid user data', 'invalid_data')
            uid = data['user_id']
            if type(uid) is not int or uid <= 0:
                return error(400, 'Invalid user data', 'invalid_data')

            if reactivate:
                result = UserManagementReactivateV68(auth).reactivate_internal_user(
                    token, uid)
            else:
                result = UserManagementDeactivateV68(auth).deactivate_internal_user(
                    token, uid)
        except UserManagementForbidden as exc:
            if str(exc) == 'Invalid session':
                return error(401, 'Unauthorized', 'unauthorized')
            protected = str(exc) in {
                'Self-deactivation forbidden', 'Privileged account protected',
                'Admin account protected',
            }
            return error(403, 'Forbidden',
                         'protected_account' if protected else 'forbidden')
        except (UserDeactivationNotFound, UserReactivationNotFound):
            return error(404, 'User not found', 'not_found')
        except (UserDeactivationError, UserReactivationError) as exc:
            code = ('credentials_missing' if str(exc) == 'Account credentials missing'
                    else 'state_conflict')
            return error(409, 'Status change not possible', code)
        except (psycopg.Error, RuntimeError, ValueError, TypeError):
            logging.error('V7.7 user status service unavailable')
            return error(503, 'User management unavailable', 'unavailable')

        return self.send_json(200, {
            'status': 'ok',
            'user': {
                'id': result['id'],
                'active': result['active'],
                'session_version': result['session_version'],
            },
        })
