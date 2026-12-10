package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun PaymentApiScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val clipboard = LocalClipboardManager.current
    val scope = rememberCoroutineScope()
    var token by remember { mutableStateOf("") }
    var amount by remember { mutableStateOf("100") }
    var finalUrl by remember { mutableStateOf("https://example.com/paid") }
    var sessionKey by remember { mutableStateOf("session-${System.currentTimeMillis()}") }
    var txn by remember { mutableStateOf("") }
    var created by remember { mutableStateOf<MerchantPaymentDto?>(null) }
    var result by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf(0) }

    LaunchedEffect(session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        runCatching { viewModel.repository.developerDocs() }
            .onSuccess { result = it.toString().take(400) }
            .onFailure { error = it.message }
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Payment API", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(tab == 0, { tab = 0 }, text = { Text("Create") })
            Tab(tab == 1, { tab = 1 }, text = { Text("Verify") })
            Tab(tab == 2, { tab = 2 }, text = { Text("Pay") })
            Tab(tab == 3, { tab = 3 }, text = { Text("Manage") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            result?.let { Text(it, color = CfbMint, style = MaterialTheme.typography.bodySmall) }
            when (tab) {
                0 -> {
                    CfbTextField(token, { token = it }, "API key")
                    CfbTextField(amount, { amount = it }, "Amount", keyboardType = KeyboardType.Decimal)
                    CfbTextField(finalUrl, { finalUrl = it }, "Final URL")
                    CfbTextField(sessionKey, { sessionKey = it }, "Session key")
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Create payment request", {
                        scope.launch {
                            busy = true
                            runCatching {
                                viewModel.repository.createPaymentRequest(
                                    token.trim(), amount.toDoubleOrNull() ?: 0.0,
                                    finalUrl.trim(), sessionKey.trim())
                            }.onSuccess { created = it; txn = it.txn; result = "Created ${it.txn}" }
                                .onFailure { error = it.message }
                            busy = false
                        }
                    }, loading = busy)
                    created?.let { request ->
                        Spacer(Modifier.height(12.dp))
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp)) {
                            Column(Modifier.padding(14.dp)) {
                                Text("Txn ${request.txn}", style = MaterialTheme.typography.titleMedium)
                                InfoRow("Amount", formatMoney(request.amount))
                                InfoRow("Status", request.status)
                                InfoRow("Merchant", request.merchantName ?: "")
                                InfoRow("Session", request.sessionKey)
                                InfoRow("UPI ID", request.upiId ?: "")
                                Text(request.paymentUrl ?: "", color = CfbGold)
                                request.guestPaymentUrl?.let {
                                    Text(it, color = CfbGold, style = MaterialTheme.typography.bodySmall)
                                }
                                TextButton(onClick = { clipboard.setText(AnnotatedString(request.txn)) }) {
                                    Text("Copy transaction code")
                                }
                                request.guestPaymentUrl?.let {
                                    TextButton(onClick = { clipboard.setText(AnnotatedString(it)) }) {
                                        Text("Copy guest checkout link")
                                    }
                                }
                            }
                        }
                    }
                }
                1 -> {
                    CfbTextField(token, { token = it }, "API key")
                    CfbTextField(txn, { txn = it }, "Transaction code")
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Verify payment", {
                        scope.launch {
                            busy = true
                            runCatching { viewModel.repository.verifyPaymentRequest(token.trim(), txn.trim()) }
                                .onSuccess { result = it.toString() }
                                .onFailure { error = it.message }
                            busy = false
                        }
                    }, loading = busy)
                }
                3 -> {
                    CfbTextField(token, { token = it }, "API key (for refund)")
                    CfbTextField(txn, { txn = it }, "Transaction code")
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        CfbButton("Cancel pending", {
                            scope.launch {
                                busy = true
                                runCatching { viewModel.repository.cancelDeveloperPayment(txn.trim()) }
                                    .onSuccess { result = it.toString(); txn = "" }
                                    .onFailure { error = it.message }
                                busy = false
                            }
                        }, loading = busy)
                        CfbButton("Refund paid", {
                            scope.launch {
                                busy = true
                                runCatching { viewModel.repository.refundDeveloperPayment(token.trim(), txn.trim()) }
                                    .onSuccess { result = it.toString() }
                                    .onFailure { error = it.message }
                                busy = false
                            }
                        }, loading = busy)
                    }
                    Text("Refunds return money to the original payer and are recorded on the merchant ledger.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.labelSmall)
                }
                else -> {
                    CfbTextField(txn, { txn = it }, "Transaction code")
                    var source by remember { mutableStateOf("balance") }
                    var card by remember { mutableStateOf("") }
                    var pin by remember { mutableStateOf("") }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("balance", "debit", "prepaid", "credit").forEach { option ->
                            FilterChip(source == option, { source = option }, label = { Text(option) })
                        }
                    }
                    if (source != "balance") {
                        CfbTextField(card, { card = it }, "Card number", keyboardType = KeyboardType.Number)
                        CfbTextField(pin, { pin = it }, "Card PIN", keyboardType = KeyboardType.NumberPassword, password = true)
                    }
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Pay merchant request", {
                        scope.launch {
                            busy = true
                            runCatching { viewModel.repository.payPaymentRequest(txn.trim(), source, card, pin) }
                                .onSuccess { result = "Paid ${txn.trim()}" }
                                .onFailure { error = it.message }
                            busy = false
                        }
                    }, loading = busy)
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }
}
