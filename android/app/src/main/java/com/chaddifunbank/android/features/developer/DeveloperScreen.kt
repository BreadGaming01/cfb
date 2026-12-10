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
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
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
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

@Composable
fun DeveloperScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var tokens by remember { mutableStateOf<List<DeveloperTokenDto>>(emptyList()) }
    var payments by remember { mutableStateOf<List<PaymentRequestDto>>(emptyList()) }
    var overview by remember { mutableStateOf<JsonObject?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var showCreate by remember { mutableStateOf(false) }
    var secret by remember { mutableStateOf<String?>(null) }
    var webhookSecret by remember { mutableStateOf("") }
    var activeSecret by remember { mutableStateOf("") }
    var webhookFor by remember { mutableStateOf<DeveloperTokenDto?>(null) }
    var refresh by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching {
            tokens = viewModel.repository.tokens()
            payments = viewModel.repository.developerPayments()
            overview = viewModel.repository.developerOverview()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Developer", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(tab == 0, { tab = 0 }, text = { Text("API keys") })
            Tab(tab == 1, { tab = 1 }, text = { Text("Payments") })
            Tab(tab == 2, { tab = 2 }, text = { Text("Overview") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            if (loading) Text("Loading...")
            when (tab) {
                0 -> {
                    CfbButton("Create API key", { showCreate = true })
                    Spacer(Modifier.height(8.dp))
                    if (tokens.isEmpty() && !loading) EmptyPane("No API keys")
                    tokens.forEach { token ->
                        Card(
                            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp),
                            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        ) {
                            Column(Modifier.padding(14.dp)) {
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(token.label.ifBlank { "API key" },
                                        style = MaterialTheme.typography.titleMedium)
                                    StatusPill(if (token.isActive) "active" else "revoked")
                                }
                                Text("${token.environment} · ${token.appName.ifBlank { "No app name" }}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(token.merchantName.ifBlank { "No merchant name" },
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(token.token, style = MaterialTheme.typography.bodySmall)
                                Text("Requests ${token.requestCount} · ${token.failureCount} failed",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                                Text("Created ${formatDate(token.createdAt)}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                                token.lastUsedAt?.let {
                                    Text("Last used ${formatDate(it)}",
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.labelSmall)
                                }
                                token.lastError?.let {
                                    Text(it, color = MaterialTheme.colorScheme.error,
                                        style = MaterialTheme.typography.labelSmall)
                                }
                                if (token.isActive) {
                                    Row {
                                        TextButton(onClick = {
                                            scope.launch {
                                                runCatching { viewModel.repository.regenerateToken(token.id) }
                                                    .onSuccess { obj ->
                                                        secret = obj["secret"]?.jsonPrimitive?.content
                                                            ?: obj["token"]?.jsonObject?.get("token")?.jsonPrimitive?.content
                                                        activeSecret = secret.orEmpty()
                                                        webhookSecret = obj["token"]?.jsonObject
                                                            ?.get("webhook_secret")?.jsonPrimitive?.content.orEmpty()
                                                        refresh++
                                                    }
                                                    .onFailure { error = it.message }
                                            }
                                        }) { Text("Regenerate") }
                                        TextButton(onClick = { webhookFor = token }) { Text("Webhook") }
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
                    }
                }
                1 -> {
                    if (payments.isEmpty() && !loading) EmptyPane("No merchant payments")
                    payments.forEach { payment ->
                        Card(
                            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp),
                            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        ) {
                            Column(Modifier.padding(14.dp)) {
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(formatMoney(payment.amount), color = CfbMint,
                                        style = MaterialTheme.typography.titleMedium)
                                    StatusPill(payment.status)
                                }
                                Text(payment.description.ifBlank { "Payment request" })
                                Text("Txn ${payment.txnCode}", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.bodySmall)
                                Text("Session ${payment.sessionKey}", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                                payment.paymentMethod?.let {
                                    Text("Method $it", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.labelSmall)
                                }
                                Text(formatDate(payment.createdAt),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                                Row {
                                    if (payment.status == "pending") {
                                        TextButton(onClick = {
                                            scope.launch {
                                                runCatching { viewModel.repository.cancelDeveloperPayment(payment.txnCode) }
                                                    .onSuccess { refresh++ }
                                                    .onFailure { error = it.message }
                                            }
                                        }) { Text("Cancel") }
                                    }
                                    if (payment.status == "paid" && activeSecret.isNotBlank()) {
                                        TextButton(onClick = {
                                            scope.launch {
                                                runCatching {
                                                    viewModel.repository.refundDeveloperPayment(
                                                        activeSecret, payment.txnCode)
                                                }.onSuccess { refresh++ }
                                                    .onFailure { error = it.message }
                                            }
                                        }) { Text("Refund") }
                                    }
                                    payment.paymentUrl?.let {
                                        TextButton(onClick = { copy(context, it) }) { Text("Copy link") }
                                    }
                                    payment.guestPaymentUrl?.let {
                                        TextButton(onClick = { copy(context, it) }) { Text("Guest link") }
                                    }
                                }
                            }
                        }
                    }
                }
                else -> {
                    val stats = overview?.get("stats")?.jsonObject
                    Card(
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(Modifier.padding(16.dp)) {
                            Text("Merchant overview", style = MaterialTheme.typography.titleMedium)
                            StatLine("Requests", stats?.get("requests")?.jsonPrimitive?.intOrNull ?: 0)
                            StatLine("Successful requests", stats?.get("successful_requests")?.jsonPrimitive?.intOrNull ?: 0)
                            StatLine("Successful payments", stats?.get("successful_payments")?.jsonPrimitive?.intOrNull ?: 0)
                            StatLine("Pending payments", stats?.get("pending_payments")?.jsonPrimitive?.intOrNull ?: 0)
                            StatLine("Failed payments", stats?.get("failed_payments")?.jsonPrimitive?.intOrNull ?: 0)
                            Text("Revenue: ${formatMoney(stats?.get("revenue")?.jsonPrimitive?.content?.toDoubleOrNull() ?: 0.0)}",
                                color = CfbMint, modifier = Modifier.padding(top = 8.dp))
                            Text("UPI ID: ${overview?.get("upi_id")?.jsonPrimitive?.content ?: "—"}",
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    Text("Payment engine", style = MaterialTheme.typography.titleMedium)
                    Text("Create a request, share its payment link or guest checkout link, then verify with the API. " +
                        "Signed webhooks report paid, cancelled and refunded events. UPI links such as " +
                        "upi://pay?pa=YOUR_ID@cfb&am=100 are accepted by the QR scanner.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodySmall)
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }

    if (showCreate) {
        CreateTokenDialog(
            onDismiss = { showCreate = false },
            onCreate = { label, merchant, environment, appName, expires ->
                scope.launch {
                    runCatching {
                        viewModel.repository.createToken(label, merchant, environment, appName, expires)
                    }.onSuccess {
                        showCreate = false
                        secret = it.token
                        webhookSecret = it.webhookSecret
                        activeSecret = it.token
                        refresh++
                    }.onFailure { error = it.message }
                }
            },
        )
    }
    secret?.let { value ->
        SecretDialog(value, webhookSecret, onDismiss = { secret = null }, context = context)
    }
    webhookFor?.let { token ->
        WebhookDialog(token, onDismiss = { webhookFor = null }) { url, callback ->
            scope.launch {
                runCatching { viewModel.repository.configureTokenWebhook(token.id, url, callback) }
                    .onSuccess { webhookFor = null; refresh++ }
                    .onFailure { error = it.message }
            }
        }
    }
}

@Composable
private fun StatLine(label: String, value: Int) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value.toString(), style = MaterialTheme.typography.titleSmall)
    }
}

@Composable
private fun SecretDialog(value: String, webhookSecret: String, onDismiss: () -> Unit,
                         context: Context) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Copy your new API key") },
        text = {
            Column {
                Text("This secret is shown once. Store it on your server, never in the app.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(8.dp))
                Text(value, style = MaterialTheme.typography.bodySmall, color = CfbMint)
                if (webhookSecret.isNotBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text("Webhook signing secret (X-CFB-Signature):",
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(webhookSecret, style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { copy(context, value); onDismiss() }) { Text("Copy and close") }
        },
    )
}

@Composable
private fun WebhookDialog(token: DeveloperTokenDto, onDismiss: () -> Unit,
                          onSave: (String, String) -> Unit) {
    var webhook by remember { mutableStateOf(token.webhookUrl) }
    var callback by remember { mutableStateOf(token.callbackUrl) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Webhook for ${token.label}") },
        text = {
            Column {
                CfbTextField(webhook, { webhook = it }, "Webhook URL (public https)")
                Spacer(Modifier.height(8.dp))
                CfbTextField(callback, { callback = it }, "Browser callback URL (optional)")
                Text("Events: payment.paid, payment.cancelled, payment.refunded. Signature: X-CFB-Signature.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall)
            }
        },
        confirmButton = {
            TextButton(onClick = { onSave(webhook.trim(), callback.trim()) }) { Text("Save") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun CreateTokenDialog(onDismiss: () -> Unit,
                              onCreate: (String, String, String, String, Int?) -> Unit) {
    var label by remember { mutableStateOf("Android integration") }
    var merchant by remember { mutableStateOf("") }
    var environment by remember { mutableStateOf("production") }
    var appName by remember { mutableStateOf("Chaddi Fun Bank Android") }
    var expires by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Create API key") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                CfbTextField(label, { label = it }, "Label")
                Spacer(Modifier.height(8.dp))
                CfbTextField(merchant, { merchant = it }, "Merchant name (optional)")
                Spacer(Modifier.height(8.dp))
                CfbTextField(appName, { appName = it }, "Application name")
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("production", "test").forEach { option ->
                        TextButton(onClick = { environment = option }) {
                            Text(if (environment == option) "● $option" else option)
                        }
                    }
                }
                CfbTextField(expires, { expires = it }, "Expiry days (optional)")
            }
        },
        confirmButton = {
            TextButton(
                enabled = label.isNotBlank(),
                onClick = {
                    onCreate(label.trim(), merchant.trim(), environment, appName.trim(),
                        expires.toIntOrNull())
                },
            ) { Text("Create") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private fun copy(context: Context, value: String) {
    val manager = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    manager.setPrimaryClip(ClipData.newPlainText("CFB API key", value))
}
