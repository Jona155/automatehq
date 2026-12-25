import logging
import uuid

from flask import Blueprint, request, g

from ..auth_utils import token_required
from ..repositories.whatsapp_repository import (
    WhatsAppGroupConfigRepository,
    WhatsAppNotificationSettingsRepository,
)
from ..models.apartments import ApartmentGroup
from ..repositories.user_repository import UserRepository
from ..services.whatsapp_listener_client import (
    WhatsAppAuthError,
    WhatsAppBadRequestError,
    WhatsAppListenerClient,
    WhatsAppListenerError,
    WhatsAppNotConnectedError,
)
from .utils import api_response

logger = logging.getLogger(__name__)

whatsapp_settings_bp = Blueprint('whatsapp_settings', __name__, url_prefix='/api/whatsapp')

config_repo = WhatsAppGroupConfigRepository()
notification_repo = WhatsAppNotificationSettingsRepository()
user_repo = UserRepository()


def _get_client():
    client = WhatsAppListenerClient.from_env()
    if client is None:
        return None, api_response(
            status_code=503,
            message="WhatsApp listener not configured",
            error="WA_LISTENER_URL is not set",
        )
    return client, None


def _config_to_dict(config):
    if config is None:
        return None
    return {
        'chat_id': config.chat_id,
        'chat_name': config.chat_name,
        'previous_month_cutoff_day': config.previous_month_cutoff_day,
        'last_seen_timestamp': config.last_seen_timestamp.isoformat() if config.last_seen_timestamp else None,
        'is_active': config.is_active,
    }


def _notification_settings_to_dict(settings):
    if settings is None:
        # Sensible defaults for a business that hasn't configured anything yet.
        return {
            'enabled': False,
            'start_day': 1,
            'end_day': 31,
            'destination_user_ids': [],
        }
    return {
        'enabled': settings.enabled,
        'start_day': settings.start_day,
        'end_day': settings.end_day,
        'destination_user_ids': [str(uid) for uid in (settings.destination_user_ids or [])],
    }


@whatsapp_settings_bp.route('/notification-settings', methods=['GET'])
@token_required
def get_notification_settings():
    """Return the current business's new-card notification settings (defaults if unset)."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    settings = notification_repo.get_by_business(business_id)
    return api_response(data=_notification_settings_to_dict(settings))


@whatsapp_settings_bp.route('/notification-settings', methods=['PUT'])
@token_required
def update_notification_settings():
    """Upsert the new-card notification settings for the current business."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    data = request.get_json() or {}

    enabled = data.get('enabled', False)
    if not isinstance(enabled, bool):
        return api_response(status_code=400, message="enabled must be a boolean", error="Bad Request")

    def _valid_day(value):
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 31

    start_day = data.get('start_day')
    end_day = data.get('end_day')
    if not _valid_day(start_day) or not _valid_day(end_day):
        return api_response(status_code=400, message="start_day and end_day must be integers 1–31", error="Bad Request")

    raw_ids = data.get('destination_user_ids', [])
    if not isinstance(raw_ids, list):
        return api_response(status_code=400, message="destination_user_ids must be a list", error="Bad Request")

    # Validate every id is a real, active user of THIS business.
    validated_ids = []
    for raw in raw_ids:
        user = None
        try:
            user = user_repo.get_by_id(uuid.UUID(str(raw)))
        except (ValueError, AttributeError, TypeError):
            user = None
        if not user or user.business_id != business_id:
            return api_response(
                status_code=400,
                message="destination_user_ids must reference users of this business",
                error="Bad Request",
            )
        validated_ids.append(str(user.id))

    if enabled and not validated_ids:
        return api_response(
            status_code=400,
            message="At least one recipient is required when notifications are enabled",
            error="Bad Request",
        )

    settings = notification_repo.upsert(
        business_id,
        enabled=enabled,
        start_day=start_day,
        end_day=end_day,
        destination_user_ids=validated_ids,
    )
    return api_response(data=_notification_settings_to_dict(settings), message="Notification settings updated")


@whatsapp_settings_bp.route('/status', methods=['GET'])
@token_required
def get_status():
    """Proxy to listener /api/status. Returns {connected, hasAuth}."""
    client, err = _get_client()
    if err:
        return err
    try:
        return api_response(data=client.status())
    except WhatsAppListenerError as e:
        logger.warning(f"WhatsApp listener unreachable: {e}")
        return api_response(status_code=503, message="WhatsApp listener unreachable", error=str(e))


@whatsapp_settings_bp.route('/qr', methods=['GET'])
@token_required
def get_qr():
    """Proxy to listener /api/qr. Returns {qrDataUrl: string | null}."""
    client, err = _get_client()
    if err:
        return err
    try:
        return api_response(data=client.qr())
    except WhatsAppListenerError as e:
        logger.warning(f"WhatsApp listener unreachable: {e}")
        return api_response(status_code=503, message="WhatsApp listener unreachable", error=str(e))


@whatsapp_settings_bp.route('/disconnect', methods=['POST'])
@token_required
def disconnect():
    """Proxy to listener POST /api/disconnect. Unlinks the paired WhatsApp device and forces the listener into QR-wait state."""
    client, err = _get_client()
    if err:
        return err
    try:
        client.disconnect()
        return api_response(message="WhatsApp device disconnected")
    except WhatsAppBadRequestError as e:
        return api_response(status_code=400, message="No active WhatsApp connection to disconnect", error=str(e))
    except WhatsAppAuthError as e:
        logger.error(f"Listener auth failure: {e}")
        return api_response(status_code=500, message="WhatsApp listener auth misconfigured", error="Server Error")
    except WhatsAppListenerError as e:
        logger.warning(f"listener.disconnect failed: {e}")
        return api_response(status_code=502, message="Failed to disconnect WhatsApp", error=str(e))


@whatsapp_settings_bp.route('/config', methods=['GET'])
@token_required
def get_config():
    """Return the current business's WhatsApp group config, or null."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    config = config_repo.get_by_business(business_id)
    return api_response(data=_config_to_dict(config))


@whatsapp_settings_bp.route('/config', methods=['PATCH'])
@token_required
def update_config():
    """Update the month-cutoff day for the current business's WhatsApp group."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    data = request.get_json() or {}
    if 'previous_month_cutoff_day' not in data:
        return api_response(status_code=400, message="previous_month_cutoff_day is required", error="Bad Request")

    day = data['previous_month_cutoff_day']
    if not isinstance(day, int) or isinstance(day, bool) or not (1 <= day <= 31):
        return api_response(status_code=400, message="previous_month_cutoff_day must be an integer 1–31", error="Bad Request")

    config = config_repo.update_cutoff_day(business_id, day)
    if config is None:
        return api_response(status_code=404, message="No WhatsApp group linked", error="Not Found")

    return api_response(data=_config_to_dict(config), message="WhatsApp settings updated")


@whatsapp_settings_bp.route('/groups', methods=['GET'])
@token_required
def list_groups():
    """
    List WhatsApp groups from the listener. Each group carries an is_linked flag
    (true if any business has already linked it — protects against collisions).
    """
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    client, err = _get_client()
    if err:
        return err

    try:
        groups = client.list_groups()
    except WhatsAppNotConnectedError as e:
        return api_response(status_code=503, message="WhatsApp listener not connected", error=str(e))
    except WhatsAppListenerError as e:
        logger.warning(f"list_groups failed: {e}")
        return api_response(status_code=502, message="Failed to fetch groups from listener", error=str(e))

    # Which chat_ids are already linked to this business — highlight in UI.
    my_config = config_repo.get_by_business(business_id)
    my_chat_id = my_config.chat_id if my_config else None

    result = [
        {
            'chat_id': chat_id,
            'chat_name': name or chat_id,  # fallback for empty group names
            'is_linked_to_me': chat_id == my_chat_id,
        }
        for chat_id, name in groups.items()
    ]
    # Stable ordering: linked-to-me first, then alphabetical
    result.sort(key=lambda g: (not g['is_linked_to_me'], (g['chat_name'] or '').lower()))
    return api_response(data=result)


@whatsapp_settings_bp.route('/link', methods=['POST'])
@token_required
def create_link():
    """Link a WhatsApp group to the current business. Registers with the listener, then persists the config."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    data = request.get_json() or {}
    chat_id = data.get('chat_id')
    if not chat_id:
        return api_response(status_code=400, message="chat_id is required", error="Bad Request")

    # Guard: business already linked
    if config_repo.get_by_business(business_id):
        return api_response(
            status_code=409,
            message="This business already has a WhatsApp group linked — unlink it first",
            error="Conflict",
        )
    # Guard: chat_id already linked to another business
    # (or in use as an apartments group: work cards and receipts must not mix)
    existing_for_chat = config_repo.get_by_chat_id(chat_id) or ApartmentGroup.query.filter_by(chat_id=chat_id).first()
    if existing_for_chat:
        return api_response(
            status_code=409,
            message="This WhatsApp group is already linked to another business",
            error="Conflict",
        )

    client, err = _get_client()
    if err:
        return err

    # Register with the listener FIRST — if that fails, don't persist.
    try:
        client.register(chat_id)
    except WhatsAppNotConnectedError as e:
        return api_response(status_code=503, message="WhatsApp listener not connected", error=str(e))
    except WhatsAppAuthError as e:
        logger.error(f"Listener auth failure: {e}")
        return api_response(status_code=500, message="WhatsApp listener auth misconfigured", error="Server Error")
    except (WhatsAppBadRequestError, WhatsAppListenerError) as e:
        logger.warning(f"listener.register failed for chat_id={chat_id}: {e}")
        return api_response(status_code=502, message="Failed to register group with listener", error=str(e))

    # Best-effort lookup of the group name.
    chat_name = None
    try:
        groups = client.list_groups()
        chat_name = groups.get(chat_id) or None
    except WhatsAppListenerError:
        pass

    config = config_repo.create(
        business_id=business_id,
        chat_id=chat_id,
        chat_name=chat_name,
        is_active=True,
    )
    return api_response(data=_config_to_dict(config), message="WhatsApp group linked successfully")


@whatsapp_settings_bp.route('/link', methods=['DELETE'])
@token_required
def delete_link():
    """Unlink the current business's WhatsApp group. Unregisters from the listener (best-effort), then deletes the config."""
    business_id = g.business_id
    if not business_id:
        return api_response(status_code=403, message="No business context", error="Forbidden")

    config = config_repo.get_by_business(business_id)
    if not config:
        return api_response(status_code=404, message="No WhatsApp group linked", error="Not Found")

    chat_id = config.chat_id

    client = WhatsAppListenerClient.from_env()
    if client is not None:
        try:
            client.unregister(chat_id)
        except WhatsAppListenerError as e:
            logger.warning(f"listener.unregister failed for chat_id={chat_id} (deleting local config anyway): {e}")

    config_repo.delete_by_business(business_id)
    return api_response(message="WhatsApp group unlinked")
