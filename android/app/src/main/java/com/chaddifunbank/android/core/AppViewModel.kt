package com.chaddifunbank.android.core

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class AppUiState(
    val serverUrl: String = "",
    val initialized: Boolean = false,
    val busy: Boolean = false,
    val user: UserDto? = null,
    val error: String? = null,
    val pendingQr: String? = null,
)

class AppViewModel(application: Application) : AndroidViewModel(application) {
    val repository = AppRepository(application)
    private val _state = MutableStateFlow(AppUiState())
    val state: StateFlow<AppUiState> = _state.asStateFlow()

    private var started = false

    init {
        viewModelScope.launch {
            repository.settings.serverUrl.collect { url ->
                _state.update { it.copy(serverUrl = url) }
                if (!started && url.isNotBlank()) {
                    started = true
                    repository.api.configure(url)
                    val user = repository.bootstrap()
                    _state.update { it.copy(user = user, initialized = true) }
                } else if (!started && url.isBlank()) {
                    started = true
                    _state.update { it.copy(initialized = true) }
                }
            }
        }
    }

    fun saveServer(rawUrl: String, onSuccess: (HealthData) -> Unit) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, error = null) }
            runCatching { repository.saveServer(rawUrl) }
                .onSuccess { health ->
                    _state.update {
                        it.copy(
                            serverUrl = ServerUrl.normalize(rawUrl) ?: rawUrl,
                            busy = false,
                            user = null,
                            error = null,
                        )
                    }
                    onSuccess(health)
                }
                .onFailure { error ->
                    _state.update {
                        it.copy(busy = false, error = connectionMessage(error, rawUrl))
                    }
                }
        }
    }

    fun testServer(rawUrl: String, onSuccess: (HealthData) -> Unit) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, error = null) }
            runCatching { repository.checkServer(rawUrl) }
                .onSuccess {
                    _state.update { state -> state.copy(busy = false, error = null) }
                    onSuccess(it)
                }
                .onFailure { error ->
                    _state.update { state ->
                        state.copy(busy = false, error = connectionMessage(error, rawUrl))
                    }
                }
        }
    }

    private fun connectionMessage(error: Throwable, rawUrl: String): String {
        val detail = error.message?.takeIf { it.isNotBlank() }
            ?: error.javaClass.simpleName
        return "$detail\nServer: ${rawUrl.trim()}\n" +
            "Check that the server is running, the phone and computer are on the same Wi-Fi, " +
            "and use the computer's LAN IP (not localhost or 0.0.0.0)."
    }

    fun login(email: String, password: String, onSuccess: () -> Unit) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, error = null) }
            runCatching { repository.login(email, password) }
                .onSuccess { user ->
                    _state.update { it.copy(busy = false, user = user, error = null) }
                    onSuccess()
                }
                .onFailure {
                    _state.update { state -> state.copy(busy = false, error = it.message ?: "Login failed") }
                }
        }
    }

    fun register(
        username: String,
        email: String,
        password: String,
        confirm: String,
        onSuccess: () -> Unit,
    ) {
        viewModelScope.launch {
            _state.update { it.copy(busy = true, error = null) }
            runCatching { repository.register(username, email, password, confirm) }
                .onSuccess {
                    _state.update { state -> state.copy(busy = false, error = null) }
                    onSuccess()
                }
                .onFailure {
                    _state.update { state -> state.copy(busy = false, error = it.message ?: "Registration failed") }
                }
        }
    }

    fun logout(onDone: () -> Unit = {}) {
        viewModelScope.launch {
            repository.logout()
            _state.update { it.copy(user = null, error = null, pendingQr = null) }
            onDone()
        }
    }

    fun refreshUser(onDone: (UserDto?) -> Unit = {}) {
        viewModelScope.launch {
            val user = repository.bootstrap()
            _state.update { it.copy(user = user) }
            onDone(user)
        }
    }

    fun setPendingQr(payload: String) {
        _state.update { it.copy(pendingQr = payload) }
    }

    fun consumePendingQr(): String? {
        val value = _state.value.pendingQr
        _state.update { it.copy(pendingQr = null) }
        return value
    }

    fun clearError() {
        _state.update { it.copy(error = null) }
    }

    fun setError(message: String) {
        _state.update { it.copy(error = message) }
    }
}
