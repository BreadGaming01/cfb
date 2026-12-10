package com.chaddifunbank.android.features.auth

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AccountCircle
import androidx.compose.material.icons.outlined.AlternateEmail
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.ui.components.CfbBrandMark
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.theme.CfbCyan
import com.chaddifunbank.android.ui.theme.CfbMint

@Composable
private fun AuthBackground(content: @Composable () -> Unit) {
    Box(
        Modifier
            .fillMaxSize()
            .background(
                androidx.compose.ui.graphics.Brush.verticalGradient(
                    listOf(MaterialTheme.colorScheme.background, MaterialTheme.colorScheme.surface)
                )
            )
    ) { content() }
}

@Composable
fun ServerSetupScreen(
    viewModel: AppViewModel,
    onConnected: () -> Unit,
) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    var url by rememberSaveable { mutableStateOf(state.serverUrl.ifBlank { "http://10.0.2.2:12000" }) }
    var healthMessage by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(state.serverUrl) {
        if (state.serverUrl.isNotBlank() && url.isBlank()) url = state.serverUrl
    }

    AuthBackground {
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 36.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.height(24.dp))
            CfbBrandMark(Modifier.size(78.dp))
            Spacer(Modifier.height(18.dp))
            Text("Chaddi Fun Bank", style = MaterialTheme.typography.headlineMedium)
            Text("Republic of Lania · BRAD", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(28.dp))
            Surface(
                color = MaterialTheme.colorScheme.surface,
                shape = RoundedCornerShape(24.dp),
                tonalElevation = 2.dp,
            ) {
                Column(Modifier.padding(20.dp)) {
                    Text("Connect to your bank", style = MaterialTheme.typography.titleLarge)
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "Enter the address of the CFB server. On the Android emulator use 10.0.2.2; " +
                            "on a phone use the computer's LAN IP, for example http://192.168.1.50:12000. " +
                            "0.0.0.0 and localhost are server bind addresses, not addresses this phone can reach.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Spacer(Modifier.height(16.dp))
                    CfbTextField(
                        value = url,
                        onValueChange = { url = it; healthMessage = null },
                        label = "Server URL",
                        keyboardType = KeyboardType.Uri,
                        leadingIcon = Icons.Outlined.Wifi,
                    )
                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TextButton(onClick = {
                            viewModel.testServer(url) { health ->
                                healthMessage = "Connected · API ${health.apiVersion} · ${health.users} accounts"
                            }
                        }) { Text("Test connection") }
                        if (state.serverUrl.isNotBlank()) {
                            TextButton(onClick = {
                                viewModel.saveServer(state.serverUrl) { onConnected() }
                            }) { Text("Use saved") }
                        }
                    }
                    healthMessage?.let {
                        Text(it, color = CfbMint, style = MaterialTheme.typography.bodyMedium)
                        Spacer(Modifier.height(8.dp))
                    }
                    state.error?.let {
                        ErrorBanner(it, onDismiss = viewModel::clearError)
                        Spacer(Modifier.height(10.dp))
                    }
                    CfbButton(
                        text = "Save & continue",
                        onClick = { viewModel.saveServer(url) { onConnected() } },
                        loading = state.busy,
                    )
                }
            }
            Spacer(Modifier.height(18.dp))
            Text(
                "HTTPS is recommended. HTTP is supported for a trusted local network only.",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall,
            )
        }
    }
}

@Composable
fun LoginScreen(
    viewModel: AppViewModel,
    onLoggedIn: () -> Unit,
    onRegister: () -> Unit,
    onChangeServer: () -> Unit,
) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    var email by rememberSaveable { mutableStateOf("") }
    var password by rememberSaveable { mutableStateOf("") }

    AuthBackground {
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 30.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Spacer(Modifier.height(20.dp))
            CfbBrandMark(Modifier.size(72.dp))
            Spacer(Modifier.height(16.dp))
            Text("Welcome back", style = MaterialTheme.typography.headlineMedium)
            Text("Your money, your rules.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
            Surface(color = MaterialTheme.colorScheme.surface, shape = RoundedCornerShape(24.dp)) {
                Column(Modifier.padding(20.dp)) {
                    CfbTextField(
                        value = email,
                        onValueChange = { email = it },
                        label = "Email address",
                        keyboardType = KeyboardType.Email,
                        leadingIcon = Icons.Outlined.AlternateEmail,
                    )
                    Spacer(Modifier.height(12.dp))
                    CfbTextField(
                        value = password,
                        onValueChange = { password = it },
                        label = "Password",
                        password = true,
                        leadingIcon = Icons.Outlined.Lock,
                    )
                    Spacer(Modifier.height(14.dp))
                    state.error?.let {
                        ErrorBanner(it, onDismiss = viewModel::clearError)
                        Spacer(Modifier.height(10.dp))
                    }
                    CfbButton(
                        text = "Sign in",
                        onClick = { viewModel.login(email, password, onLoggedIn) },
                        loading = state.busy,
                        enabled = email.isNotBlank() && password.isNotBlank(),
                    )
                    Spacer(Modifier.height(12.dp))
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton(onClick = onRegister) { Text("Create account") }
                        TextButton(onClick = onChangeServer) { Text("Change server") }
                    }
                }
            }
            Spacer(Modifier.height(18.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.AccountCircle, contentDescription = null,
                    tint = CfbCyan, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text(state.serverUrl.ifBlank { "Server not configured" },
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

@Composable
fun RegisterScreen(
    viewModel: AppViewModel,
    onRegistered: () -> Unit,
    onBack: () -> Unit,
) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    var username by rememberSaveable { mutableStateOf("") }
    var email by rememberSaveable { mutableStateOf("") }
    var password by rememberSaveable { mutableStateOf("") }
    var confirm by rememberSaveable { mutableStateOf("") }

    AuthBackground {
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 28.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            CfbBrandMark(Modifier.size(64.dp))
            Spacer(Modifier.height(14.dp))
            Text("Open your account", style = MaterialTheme.typography.headlineMedium)
            Text("A new BRAD account, in a few seconds.",
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(20.dp))
            Surface(color = MaterialTheme.colorScheme.surface, shape = RoundedCornerShape(24.dp)) {
                Column(Modifier.padding(20.dp)) {
                    CfbTextField(username, { username = it }, "Username",
                        leadingIcon = Icons.Outlined.Person)
                    Spacer(Modifier.height(10.dp))
                    CfbTextField(email, { email = it }, "Email",
                        keyboardType = KeyboardType.Email,
                        leadingIcon = Icons.Outlined.AlternateEmail)
                    Spacer(Modifier.height(10.dp))
                    CfbTextField(password, { password = it }, "Password (8+ characters)",
                        password = true, leadingIcon = Icons.Outlined.Lock)
                    Spacer(Modifier.height(10.dp))
                    CfbTextField(confirm, { confirm = it }, "Confirm password",
                        password = true, leadingIcon = Icons.Outlined.Lock)
                    Spacer(Modifier.height(12.dp))
                    state.error?.let {
                        ErrorBanner(it, onDismiss = viewModel::clearError)
                        Spacer(Modifier.height(10.dp))
                    }
                    CfbButton("Create account", {
                        viewModel.register(username, email, password, confirm) {
                            onRegistered()
                        }
                    }, loading = state.busy,
                        enabled = username.isNotBlank() && email.isNotBlank() &&
                            password.length >= 8 && password == confirm)
                    Spacer(Modifier.height(10.dp))
                    TextButton(onClick = onBack, modifier = Modifier.fillMaxWidth()) {
                        Text("I already have an account")
                    }
                }
            }
            Spacer(Modifier.height(14.dp))
            Text("Your opening balance is funded by the bank administrator.",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall)
        }
    }
}
