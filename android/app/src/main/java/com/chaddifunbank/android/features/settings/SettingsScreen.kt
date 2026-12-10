package com.chaddifunbank.android.features.settings

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.theme.CfbMint

@Composable
fun SettingsScreen(
    viewModel: AppViewModel,
    onBack: () -> Unit,
    onServerChanged: () -> Unit,
    onLoggedOut: () -> Unit,
) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    var url by remember { mutableStateOf(state.serverUrl) }
    var message by remember { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Settings", onBack = onBack)
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        ) {
            SectionTitle("Server")
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                shape = RoundedCornerShape(18.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text("The app talks to the Flask server over its versioned API. " +
                        "Use the LAN address shown by the server at startup.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodySmall)
                    Spacer(Modifier.height(10.dp))
                    CfbTextField(url, { url = it }, "Server URL", keyboardType = KeyboardType.Uri)
                    Spacer(Modifier.height(8.dp))
                    Row {
                        TextButton(onClick = {
                            viewModel.testServer(url) { health ->
                                message = "Connected · ${health.users} accounts · API ${health.apiVersion}"
                            }
                        }) { Text("Test") }
                        TextButton(onClick = {
                            viewModel.saveServer(url) {
                                message = "Server saved"
                                onServerChanged()
                            }
                        }) { Text("Save") }
                    }
                    message?.let { Text(it, color = CfbMint) }
                    state.error?.let { ErrorBanner(it, onDismiss = viewModel::clearError) }
                }
            }
            Spacer(Modifier.height(16.dp))
            SectionTitle("Session")
            CfbButton("Sign out", { viewModel.logout { onLoggedOut() } })
            Spacer(Modifier.height(16.dp))
            SectionTitle("About")
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                shape = RoundedCornerShape(18.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text("Chaddi Fun Bank · Android", style = MaterialTheme.typography.titleMedium)
                    Text("Native client for the CFB Flask application.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("Currency: BRAD · Republic of Lania",
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Spacer(Modifier.height(6.dp))
                    Text("API 1.0 · Session cookie + CSRF · HTTPS recommended",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.labelSmall)
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}
