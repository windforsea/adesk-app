_VOLUMES = dict(sound_volume=50, sound_task_volume=100, sound_activity_volume=100, sound_coffee_volume=100)
_SWITCHES = dict(
    sound_muted=True, sound_task_background_only=True,
    sound_reply=True, sound_decision=True, sound_all_done=True, sound_failure=True, sound_hub_post=True,
    sound_thinking=False, sound_running=False, sound_cat_yawn=False,
    sound_coffee=True,
)
SOUND_DEFAULTS = {**_VOLUMES, **_SWITCHES}


def validate_sound_settings(settings, text):
    for key in _VOLUMES:
        if key in settings and (type(settings[key]) is not int or not 0 <= settings[key] <= 100):
            raise ValueError(text("settings_sound_volume", key=key))
    for key in _SWITCHES:
        if key in settings and type(settings[key]) is not bool:
            raise ValueError(text("settings_boolean_key", key=key))
