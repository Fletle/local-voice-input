from voice_input.runtime import ConfigStore


def test_saved_microphone_follows_its_name_after_device_renumbering(tmp_path):
    store = ConfigStore(tmp_path / 'config.json')
    store.save_device(3, 'Встроенный микрофон')
    assert store.load_device([(1, 'Встроенный микрофон')]) == 1
    assert store.load_device([(3, 'Беспроводной микрофон')]) is None


def test_dictation_refreshes_devices_before_opening_saved_microphone(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    from voice_input import app as module
    from voice_input.runtime import SessionGate

    label = 'Встроенный микрофон'
    application = module.TrayVoiceApp.__new__(module.TrayVoiceApp)
    application.model = object()
    application.model_lock = MagicMock()
    application.devices = [(3, label)]
    application.device_index = 3
    application.device_label = label
    application.config = ConfigStore(tmp_path / 'config.json')
    application.gate = SessionGate()
    application.events = MagicMock()
    application.orb = MagicMock()
    application.tray = MagicMock()
    application._set_status = MagicMock()
    application._notify = MagicMock()
    refreshed = []
    monkeypatch.setattr(module.sd, '_terminate', lambda: None)
    monkeypatch.setattr(module.sd, '_initialize', lambda: refreshed.append(True))
    monkeypatch.setattr(module.sd, 'query_devices', lambda: [
        {'name': 'Output', 'max_input_channels': 0},
        {'name': 'Microphone Array (Built-in Audio)', 'max_input_channels': 2},
    ])
    monkeypatch.setattr(module.sd, 'query_hostapis', lambda: [])
    opened = []

    class Session:
        def __init__(self, **kwargs):
            self.device_index = kwargs['device_index']

        def start(self):
            assert refreshed, 'PortAudio still has the pre-reconnect device snapshot'
            assert self.device_index == 1, 'Saved index now points to an output'
            opened.append(self.device_index)

    monkeypatch.setattr(module, 'DictationSession', Session)
    application.start_dictation()
    assert opened == [1]
    assert application.device_index == 1
    assert application.config.load_device([(1, label)]) == 1
