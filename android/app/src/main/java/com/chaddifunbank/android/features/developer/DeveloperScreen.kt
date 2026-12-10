package com.chaddifunbank.android.features.developer

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.DeveloperTokenDto
import com.chaddifunbank.android.core.PaymentRequestDto
import com.chaddifunbank.android.core.formatDate
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.StatusPill
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun DeveloperScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var tokens by remember { mutableStateOf<List<DeveloperTokenDto>>(emptyList()) }
    var payments by remember { mutableStateOf<List<PaymentRequestDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var showCreate by remember { mutableStateOf(false) }
    var refresh by remember { mutableStateOf(0) }

    LaunchedEffect(tab, refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching {
            if (tab == 0) tokens = viewModel.repository.tokens()
            else payments = viewModel.repository.developerPayments()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Developer", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("API keys") })
            Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Payments") })
        }
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        ) {
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            if (loading) Text("Loading...")
            if (tab == 0) {
                CfbButton("Create API key", { showCreate = true })
                Spacer(Modifier.height(8.dp))
                if (tokens.isEmpty() && !loading) EmptyPane("No API keys")
                tokens.forEach { token ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Column(Modifier.padding(14.dp)) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                Text(token.label.ifBlank { "API key" },
                                    style = MaterialTheme.typography.titleMedium)
                                StatusPill(if (token.isActive) "active" else "revoked")
                            }
                            Text(token.merchantName.ifBlank { "No merchant name" },
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                Text(token.token.take(24) + "…", style = MaterialTheme.typography.bodySmall)
                                IconButton(onClick = { copy(context, token.token) }) {
                                    Icon(Icons.Outlined.ContentCopy, contentDescription = "Copy key")
                                }
                            }
                            Text(formatDate(token.createdAt),
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.labelSmall)
                            if (token.isActive) {
                                TextButton(onClick = {
                                    scope.launch {
                                        runCatching { viewModel.repository.revokeToken(token.id) }
                                            .onSuccess { refresh++ }
                                            .onFailure { error = it.message }
                                    }
                                }) { Text("Revoke") }
                            }
                        }
                    }
                }
            } else {
                if (payments.isEmpty() && !loading) EmptyPane("No merchant payments")
                payments.forEach { payment ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column {
                                Text(formatMoney(payment.amount), color = CfbMint,
                                    style = MaterialTheme.typography.titleMedium)
                                Text("Code ${payment.txnCode}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(formatDate(payment.createdAt),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                            }
                            StatusPill(payment.status)
                        }
                    }
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }

    if (showCreate) {
        CreateTokenDialog(
            onDismiss = { showCreate = false },
            onCreate = { label, merchant ->
                scope.launch {
                    runCatching { viewModel.repository.createToken(label, merchant) }
                        .onSuccess { showCreate = false; refresh++ }
                        .onFailure { error = it.message }
                }
            },
        )
    }
}

@Composable
private fun CreateTokenDialog(onDismiss: () -> Unit, onCreate: (String, String) -> Unit) {
    var label by remember { mutableStateOf("Android integration") }
    var merchant by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Create API key") },
        text = {
            Column {
                CfbTextField(label, { label = it }, "Label")
                Spacer(Modifier.height(8.dp))
                CfbTextField(merchant, { merchant = it }, "Merchant name (optional)")
            }
        },
        confirmButton = {
            TextButton(onClick = { onCreate(label, merchant) }, enabled = label.isNotBlank()) {
                Text("Create")
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private fun copy(context: Context, value: String) {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    manager.setPrimaryClip(ClipData.newPlainText("CFB API key", value))
}
