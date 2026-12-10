package com.chaddifunbank.android.features.payments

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
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.CardDto
import com.chaddifunbank.android.core.QrParser
import com.chaddifunbank.android.core.RecipientDto
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun PaymentsScreen(
    viewModel: AppViewModel,
    onBack: () -> Unit,
    onScan: () -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var error by remember { mutableStateOf<String?>(null) }
    var success by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }

    var recipientType by remember { mutableStateOf("username") }
    var recipient by remember { mutableStateOf("") }
    var amount by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }

    var qrRaw by remember { mutableStateOf("") }
    var qrRecipient by remember { mutableStateOf<RecipientDto?>(null) }
    var qrAmount by remember { mutableStateOf("") }
    var sourceType by remember { mutableStateOf("balance") }
    var sourceCard by remember { mutableStateOf("") }
    var sourceCardId by remember { mutableStateOf(0) }
    var sourcePin by remember { mutableStateOf("") }
    var purpose by remember { mutableStateOf("QR payment") }
    var cards by remember { mutableStateOf<List<CardDto>>(emptyList()) }

    LaunchedEffect(Unit) {
        runCatching { viewModel.repository.cards() }.onSuccess { cards = it }
    }

    LaunchedEffect(session.pendingQr) {
        val raw = session.pendingQr ?: return@LaunchedEffect
        viewModel.consumePendingQr()
        qrRaw = raw
        tab = 1
        QrParser.parse(raw)?.let { parsed ->
            if (parsed is QrParser.Payload.Payment && parsed.amount > 0) {
                qrAmount = parsed.amount.toString()
                purpose = parsed.description.ifBlank { purpose }
            }
            if (parsed is QrParser.Payload.Upi) {
                if (parsed.amount > 0) qrAmount = parsed.amount.toString()
                if (parsed.note.isNotBlank()) purpose = parsed.note
            }
        }
        runCatching { viewModel.repository.resolveQr(raw, payment = true) }
            .onSuccess { qrRecipient = it }
            .onFailure { error = it.message }
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Pay & transfer", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("Bank transfer") })
            Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Scan & pay") })
        }
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                .padding(16.dp),
        ) {
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            success?.let {
                Card(colors = CardDefaults.cardColors(containerColor = CfbMint.copy(alpha = 0.15f)),
                    shape = RoundedCornerShape(16.dp)) {
                    Text(it, color = CfbMint, modifier = Modifier.padding(14.dp))
                }
                Spacer(Modifier.height(8.dp))
            }
            if (tab == 0) {
                SectionTitle("Send BRAD")
                Text("Balance: ${formatMoney(session.user?.balance)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("username", "account").forEach { option ->
                        FilterChip(selected = recipientType == option, onClick = { recipientType = option },
                            label = { Text(option.replaceFirstChar { it.uppercase() }) })
                    }
                }
                Spacer(Modifier.height(8.dp))
                CfbTextField(recipient, { recipient = it },
                    if (recipientType == "account") "Recipient account number" else "Recipient username")
                Spacer(Modifier.height(8.dp))
                CfbTextField(amount, { amount = it }, "Amount (BRAD)",
                    keyboardType = KeyboardType.Decimal)
                Spacer(Modifier.height(8.dp))
                CfbTextField(description, { description = it }, "Description (optional)")
                Spacer(Modifier.height(14.dp))
                CfbButton("Send transfer", {
                    val value = amount.toDoubleOrNull()
                    if (value == null || value <= 0) {
                        error = "Enter a valid amount"
                    } else {
                        scope.launch {
                            busy = true
                            runCatching {
                                viewModel.repository.transfer(
                                    recipientType, recipient.trim(), value,
                                    description.ifBlank { "Android transfer" }
                                )
                            }.onSuccess {
                                success = "Sent ${formatMoney(value)} to ${it.recipient?.username ?: recipient}. " +
                                    "New balance: ${formatMoney(it.newBalance)}"
                                viewModel.refreshUser()
                                amount = ""
                                description = ""
                            }.onFailure { error = it.message }
                            busy = false
                        }
                    }
                }, loading = busy,
                    enabled = recipient.isNotBlank() && (amount.toDoubleOrNull() ?: 0.0) > 0)
            } else {
                SectionTitle("Scan a CFB QR")
                CfbButton("Open QR scanner", onScan)
                Spacer(Modifier.height(10.dp))
                CfbTextField(qrRaw, {
                    qrRaw = it
                    qrRecipient = null
                }, "QR payload (or scan above)")
                Spacer(Modifier.height(6.dp))
                TextButton(onClick = {
                    if (qrRaw.isBlank()) {
                        error = "Scan or paste a QR payload"
                    } else {
                        scope.launch {
                            busy = true
                            runCatching { viewModel.repository.resolveQr(qrRaw, payment = true) }
                                .onSuccess { qrRecipient = it; error = null }
                                .onFailure { error = it.message }
                            busy = false
                        }
                    }
                }) { Text("Resolve recipient") }
                qrRecipient?.let { target ->
                    Card(
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(Modifier.padding(14.dp)) {
                            Text("Paying", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.labelSmall)
                            Text(target.displayName ?: target.username ?: target.holderName ?: "CFB recipient",
                                style = MaterialTheme.typography.titleMedium)
                            target.accountNumber?.let { Text("A/C $it",
                                color = MaterialTheme.colorScheme.onSurfaceVariant) }
                            target.cardNumber?.let { Text("Card •••• ${it.takeLast(4)}",
                                color = MaterialTheme.colorScheme.onSurfaceVariant) }
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                }
                CfbTextField(qrAmount, { qrAmount = it }, "Amount (BRAD)",
                    keyboardType = KeyboardType.Decimal)
                Spacer(Modifier.height(8.dp))
                Text("Pay from", style = MaterialTheme.typography.labelLarge)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("balance", "debit", "prepaid", "credit").forEach { option ->
                        FilterChip(
                            selected = sourceType == option,
                            onClick = {
                                sourceType = option
                                sourceCard = ""
                                sourceCardId = 0
                                sourcePin = ""
                            },
                            label = { Text(option.replaceFirstChar { it.uppercase() }) },
                        )
                    }
                }
                if (sourceType != "balance") {
                    val choices = cards.filter { it.type == sourceType }
                    if (choices.isNotEmpty()) {
                        Spacer(Modifier.height(6.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            choices.take(3).forEach { card ->
                                FilterChip(
                                    selected = sourceCardId == card.id,
                                    onClick = {
                                        sourceCardId = card.id
                                        sourceCard = ""
                                        scope.launch {
                                            runCatching {
                                                viewModel.repository.cardById(card.id, card.type)
                                            }.onSuccess {
                                                sourceCard = it.cardNumber
                                            }.onFailure {
                                                sourceCardId = 0
                                                error = it.message
                                            }
                                        }
                                    },
                                    label = { Text("•••• ${card.last4}") },
                                )
                            }
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                    CfbTextField(sourceCard, { sourceCard = it }, "Card number")
                    Spacer(Modifier.height(6.dp))
                    CfbTextField(sourcePin, { sourcePin = it.filter(Char::isDigit).take(4) },
                        "Card PIN", keyboardType = KeyboardType.NumberPassword, password = true)
                }
                Spacer(Modifier.height(8.dp))
                CfbTextField(purpose, { purpose = it }, "Purpose")
                Spacer(Modifier.height(14.dp))
                CfbButton("Pay with QR", {
                    val value = qrAmount.toDoubleOrNull()
                    if (qrRecipient == null) {
                        error = "Resolve the QR recipient first"
                    } else if (value == null || value <= 0) {
                        error = "Enter a valid amount"
                    } else {
                        scope.launch {
                            busy = true
                            runCatching {
                                viewModel.repository.payQr(
                                    qrRaw, value, sourceType,
                                    sourceCard.takeIf { sourceType != "balance" },
                                    sourcePin.takeIf { sourceType != "balance" },
                                    purpose,
                                )
                            }.onSuccess {
                                success = "Paid ${formatMoney(value)} to " +
                                    (it.recipient?.displayName ?: it.recipient?.username ?: "recipient")
                                viewModel.refreshUser()
                                qrAmount = ""
                                qrRecipient = null
                                qrRaw = ""
                            }.onFailure { error = it.message }
                            busy = false
                        }
                    }
                }, loading = busy,
                    enabled = qrRaw.isNotBlank() && (qrAmount.toDoubleOrNull() ?: 0.0) > 0)
                Spacer(Modifier.height(12.dp))
                Text("QR payments are settled atomically by the bank server. " +
                    "Card payments require the card PIN.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.height(28.dp))
        }
    }
}
