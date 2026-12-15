"""Local playback. The multimedia backend is imported only for video tabs."""
from pathlib import Path

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtMultimediaWidgets import QVideoWidget

from design.icons import set_line_icon
from widgets.FocusWorkbench import tool, toolbar_viewport


def _time(ms):
    hours, rest = divmod(max(0, ms) // 1000, 3600)
    minutes, seconds = divmod(rest, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02d}:{seconds:02d}"


class VideoViewerWidget(QtWidgets.QWidget):
    def __init__(self, file_path, parent=None):
        super().__init__(parent)
        self.file_path = str(Path(file_path).resolve())
        self.setObjectName("videoViewer")
        self.video = QVideoWidget()
        self.video.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.video.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        self.video.installEventFilter(self)
        self.setFocusProxy(self.video)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(.75)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        self.status = QtWidgets.QLabel("Загружаем видео…")
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status.setObjectName("documentStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addWidget(self.video, 1)
        controls = QtWidgets.QFrame()
        controls.setObjectName("videoControls")
        box = QtWidgets.QVBoxLayout(controls)
        box.setContentsMargins(6, 4, 6, 4)
        box.setSpacing(4)
        self.seek = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Позиция воспроизведения")
        self.seek.setEnabled(False)
        self.seek.setTracking(False)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(self._show_time)
        self.seek.valueChanged.connect(self.player.setPosition)
        self.seek.setSingleStep(5000)
        self.seek.setPageStep(10000)
        box.addWidget(self.seek)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(5)
        box.addLayout(row)
        self.play_button = tool(self, "play", "Воспроизвести · Пробел", self.toggle)
        self.play_button.setEnabled(False)
        row.addWidget(self.play_button)
        self.clock = QtWidgets.QLabel("00:00 / 00:00")
        row.addWidget(self.clock)
        row.addStretch()
        loop = tool(self, "loop", "Повторять", self._loop)
        loop.setCheckable(True)
        row.addWidget(loop)
        self.speed = QtWidgets.QComboBox()
        self.speed.setAccessibleName("Скорость воспроизведения")
        for rate in (.5, .75, 1, 1.25, 1.5, 2):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(lambda: self.player.setPlaybackRate(self.speed.currentData()))
        row.addWidget(self.speed)
        self.sound = tool(self, "volume", "Выключить звук · M", self._mute)
        row.addWidget(self.sound)
        self.volume = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.volume.setAccessibleName("Громкость видео")
        self.volume.setRange(0, 100)
        self.volume.setValue(75)
        self.volume.setFixedWidth(84)
        self.volume.valueChanged.connect(self._volume)
        row.addWidget(self.volume)
        row.addWidget(tool(self, "fullscreen", "Полный экран · F", self._fullscreen))
        layout.addWidget(toolbar_viewport(controls))
        self.video.setToolTip("Пробел — пауза · ←/→ — 5 с · Двойной щелчок — полный экран · Esc — выход")
        self.player.positionChanged.connect(self._position)
        self.player.durationChanged.connect(self._duration)
        self.player.seekableChanged.connect(self.seek.setEnabled)
        self.player.playbackStateChanged.connect(self._state)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(self._error)
        self.player.setSource(QtCore.QUrl.fromLocalFile(self.file_path))

    def _status(self, status):
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            self.play_button.setEnabled(True)
            self.status.hide()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._position(self.player.duration())

    def _error(self, error, message):
        self.play_button.setEnabled(False)
        self.status.setText("Не удалось воспроизвести видео. " + message)
        self.status.show()
        self.video.setFullScreen(False)

    def _duration(self, duration):
        with QtCore.QSignalBlocker(self.seek):
            self.seek.setMaximum(min(duration, 2147483647))
        self._show_time(self.player.position())

    def _show_time(self, position):
        self.clock.setText(f"{_time(position)} / {_time(self.player.duration())}")

    def _position(self, position):
        if not self.seek.isSliderDown():
            with QtCore.QSignalBlocker(self.seek):
                self.seek.setValue(position)
            self._show_time(position)

    def _loop(self, checked):
        self.player.setLoops(-1 if checked else 1)

    def _mute(self):
        self.audio.setMuted(not self.audio.isMuted())
        self._sound_icon()

    def _sound_icon(self):
        silent = self.audio.isMuted() or not self.volume.value()
        set_line_icon(self.sound, "muted" if silent else "volume")
        self.sound.setToolTip("Включить звук · M" if self.audio.isMuted() else "Выключить звук · M")

    def _volume(self, volume):
        self.audio.setVolume(volume / 100)
        self.audio.setMuted(False)
        self._sound_icon()

    def _state(self, state):
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        set_line_icon(self.play_button, "pause" if playing else "play")
        self.play_button.setToolTip("Пауза · Пробел" if playing else "Воспроизвести · Пробел")
        self.play_button.setAccessibleName(self.play_button.toolTip())

    def toggle(self):
        if not self.play_button.isEnabled():
            return
        self.video.setFocus()
        if self.player.isPlaying():
            self.player.pause()
        else:
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()

    def _fullscreen(self):
        self.video.setFullScreen(not self.video.isFullScreen())
        self.video.setFocus()

    def eventFilter(self, watched, event):
        if watched is self.video:
            if event.type() == QtCore.QEvent.Type.MouseButtonDblClick:
                self._fullscreen()
                return True
            if event.type() == QtCore.QEvent.Type.KeyPress and not event.modifiers():
                key = event.key()
                keys = QtCore.Qt.Key
                if key == keys.Key_Space:
                    self.toggle()
                elif key == keys.Key_F or (key == keys.Key_Escape and self.video.isFullScreen()):
                    self._fullscreen()
                elif key == keys.Key_M:
                    self._mute()
                elif key in (keys.Key_Left, keys.Key_Right) and self.player.isSeekable():
                    delta = 5000 if key == keys.Key_Right else -5000
                    self.player.setPosition(max(0, min(self.player.duration(), self.player.position() + delta)))
                else:
                    return False
                return True
        return super().eventFilter(watched, event)

    def hideEvent(self, event):
        if self.player.isPlaying():
            self.player.pause()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.player.stop()
        self.video.setFullScreen(False)
        super().closeEvent(event)
