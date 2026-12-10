package com.chaddifunbank.android.features.cards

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
import androidx.compose.material.icons.outlined.AddCard
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.CardDto
import com.chaddifunbank.android.core.DocumentActions
import com.chaddifunbank.android.core.formatDate
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CardVisual
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.InfoRow
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.components.StatusPill
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun CardsScreen(
    viewModel: AppViewModel,
    onBack: () -> Unit,
    onOpenCard: (Int, String) -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    var cards by remember { mutableStateOf<List<CardDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var showRequest by remember { mutableStateOf(false) }
    var refresh by remember { mutableStateOf(0) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching { viewModel.repository.cards() }
            .onSuccess { cards = it }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Cards", onBack = onBack, actions = {
            TextButton(onClick = { showRequest = true }) {
                Icon(Icons.Outlined.AddCard, contentDescription = null)
                Spacer(Modifier.padding(2.dp))
                Text("New")
            }
        })
        when {
            loading -> LoadingPane()
            error != null && cards.isEmpty() -> ErrorPane(error!!) { refresh++ }
            cards.isEmpty() -> Column(Modifier.fillMaxSize().padding(16.dp)) {
                EmptyPane("No cards yet", "Request a debit, prepaid, or credit card.")
                CfbButton("Request a card", { showRequest = true })
            }
            else -> Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp),
            ) {
                cards.forEach { card ->
                    CardVisual(card, Modifier.padding(vertical = 6.dp))
                    Row(Modifier.fillMaxWidth().padding(bottom = 12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween) {
                        Column {
                            Text(card.status.replaceFirstChar { it.uppercase() },
                                color = if (card.status == "active") CfbMint else CfbGold,
                                style = MaterialTheme.typography.bodyMedium)
                            card.balance?.let {
                                Text("Balance ${formatMoney(it)}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                            card.outstandingBalance?.let {
                                Text("Outstanding ${formatMoney(it)}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        TextButton(onClick = { onOpenCard(card.id, card.type) }) { Text("Manage") }
                    }
                }
                CfbButton("Request another card", { showRequest = true })
                Spacer(Modifier.height(20.dp))
                error?.let { ErrorBanner(it, onDismiss = { error = null }) }
            }
        }
    }

    if (showRequest) {
        RequestCardDialog(
            onDismiss = { showRequest = false },
            onSubmit = { type, pin, initial, credit ->
                scope.launch {
                    runCatching {
                        viewModel.repository.requestCard(type, pin, initial, credit)
                    }.onSuccess {
                        showRequest = false
                        refresh++
                    }.onFailure { error = it.message }
                }
            },
        )
    }
}

@Composable
private fun RequestCardDialog(
    onDismiss: () -> Unit,
    onSubmit: (String, String, Double, Double) -> Unit,
) {
    var type by remember { mutableStateOf("debit") }
    var pin by remember { mutableStateOf("") }
    var initial by remember { mutableStateOf("0") }
    var credit by remember { mutableStateOf("10000") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Request a card") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("debit", "prepaid", "credit").forEach { option ->
                        FilterChip(selected = type == option, onClick = { type = option },
                            label = { Text(option.replaceFirstChar { it.uppercase() }) })
                    }
                }
                Spacer(Modifier.height(8.dp))
                CfbTextField(pin, { pin = it.filter(Char::isDigit).take(4) },
                    "4-digit PIN", keyboardType = KeyboardType.NumberPassword)
                Spacer(Modifier.height(8.dp))
                if (type == "prepaid") {
                    CfbTextField(initial, { initial = it }, "Initial balance (BRAD)",
                        keyboardType = KeyboardType.Decimal)
                }
                if (type == "credit") {
                    CfbTextField(credit, { credit = it }, "Requested credit limit",
                        keyboardType = KeyboardType.Decimal)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                onSubmit(type, pin, initial.toDoubleOrNull() ?: 0.0,
                    credit.toDoubleOrNull() ?: 0.0)
            }, enabled = pin.length == 4) { Text("Request") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
fun CardDetailScreen(
    viewModel: AppViewModel,
    cardId: Int,
    cardType: String,
    onBack: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var card by remember { mutableStateOf<CardDto?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var dialog by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }

    LaunchedEffect(cardId, refresh) {
        loading = true
        runCatching { viewModel.repository.cardById(cardId, cardType, includePin = true) }
            .onSuccess { card = it }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Card details", onBack = onBack)
        when {
            loading -> LoadingPane()
            error != null && card == null -> ErrorPane(error!!) { refresh++ }
            card == null -> EmptyPane("Card not found")
            else -> {
                val current = card!!
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState())
                        .padding(horizontal = 16.dp),
                ) {
                    CardVisual(current, Modifier.padding(top = 6.dp, bottom = 12.dp))
                    Card(
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(18.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Column(Modifier.padding(16.dp)) {
                            InfoRow("Status", current.status)
                            InfoRow("Card number", current.cardNumber)
                            InfoRow("Expiry", current.expiry ?: "—")
                            current.balance?.let { InfoRow("Card balance", formatMoney(it)) }
                            current.dailyLimit?.let { InfoRow("Daily limit", formatMoney(it)) }
                            current.perTransactionLimit?.let {
                                InfoRow("Per-transaction limit", formatMoney(it))
                            }
                            current.creditLimit?.let { InfoRow("Credit limit", formatMoney(it)) }
                            current.availableCredit?.let {
                                InfoRow("Available credit", formatMoney(it))
                            }
                            current.outstandingBalance?.let {
                                InfoRow("Outstanding", formatMoney(it))
                            }
                            current.minimumPayment?.let {
                                InfoRow("Minimum due", formatMoney(it))
                            }
                            current.dueDate?.let { InfoRow("Due date", formatDate(it)) }
                            current.pin?.let { InfoRow("PIN", it) }
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TextButton(onClick = {
                            scope.launch {
                                busy = true
                                runCatching {
                                    viewModel.repository.cardAction(
                                        current.type, current.cardNumber,
                                        if (current.status == "active") "lock" else "unlock"
                                    )
                                }.onSuccess { refresh++ }.onFailure { error = it.message }
                                busy = false
                            }
                        }, enabled = !busy) {
                            Text(if (current.status == "active") "Lock card" else "Unlock card")
                        }
                        TextButton(onClick = { dialog = "pin" }) { Text("Change PIN") }
                        TextButton(onClick = {
                            scope.launch {
                                busy = true
                                runCatching {
                                    viewModel.repository.downloadCardPdf(
                                        current.type, current.cardNumber
                                    )
                                }.onSuccess { DocumentActions.openPdf(context, it) }
                                    .onFailure { error = it.message }
                                busy = false
                            }
                        }, enabled = !busy) {
                            Icon(Icons.Outlined.PictureAsPdf, contentDescription = null)
                            Text("PDF")
                        }
                    }
                    when (current.type) {
                        "prepaid" -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            CfbButton("Load", { dialog = "load" }, Modifier.weight(1f))
                            CfbButton("Withdraw", { dialog = "withdraw" }, Modifier.weight(1f))
                        }
                        "credit" -> CfbButton("Pay credit card bill", { dialog = "paycredit" })
                        else -> {}
                    }
                    Spacer(Modifier.height(12.dp))
                    error?.let { ErrorBanner(it, onDismiss = { error = null }) }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }

    when (dialog) {
        "pin" -> PinDialog(
            onDismiss = { dialog = null },
            onSubmit = { old, new ->
                scope.launch {
                    busy = true
                    runCatching {
                        viewModel.repository.changeCardPin(card!!.type, card!!.cardNumber, old, new)
                    }.onSuccess { dialog = null }.onFailure { error = it.message }
                    busy = false
                }
            },
        )
        "load", "withdraw" -> AmountDialog(
            title = if (dialog == "load") "Load prepaid card" else "Withdraw from prepaid card",
            label = "Amount (BRAD)",
            onDismiss = { dialog = null },
            onSubmit = { amount ->
                scope.launch {
                    busy = true
                    runCatching {
                        if (dialog == "load") {
                            viewModel.repository.loadPrepaid(card!!.cardNumber, amount)
                        } else {
                            viewModel.repository.withdrawPrepaid(card!!.cardNumber, amount)
                        }
                    }.onSuccess { dialog = null; refresh++ }.onFailure { error = it.message }
                    busy = false
                }
            },
        )
        "paycredit" -> AmountDialog(
            title = "Pay credit card bill",
            label = "Amount (BRAD)",
            onDismiss = { dialog = null },
            onSubmit = { amount ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.payCredit(card!!.cardNumber, amount) }
                        .onSuccess { dialog = null; refresh++ }.onFailure { error = it.message }
                    busy = false
                }
            },
        )
    }
}

@Composable
private fun PinDialog(
    onDismiss: () -> Unit,
    onSubmit: (String, String) -> Unit,
) {
    var oldPin by remember { mutableStateOf("") }
    var newPin by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Change card PIN") },
        text = {
            Column {
                CfbTextField(oldPin, { oldPin = it.filter(Char::isDigit).take(4) },
                    "Current PIN", keyboardType = KeyboardType.NumberPassword)
                Spacer(Modifier.height(8.dp))
                CfbTextField(newPin, { newPin = it.filter(Char::isDigit).take(4) },
                    "New 4-digit PIN", keyboardType = KeyboardType.NumberPassword)
            }
        },
        confirmButton = {
            TextButton(onClick = { onSubmit(oldPin, newPin) },
                enabled = oldPin.length == 4 && newPin.length == 4) { Text("Update") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun AmountDialog(
    title: String,
    label: String,
    onDismiss: () -> Unit,
    onSubmit: (Double) -> Unit,
) {
    var amount by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            CfbTextField(amount, { amount = it }, label, keyboardType = KeyboardType.Decimal)
        },
        confirmButton = {
            TextButton(onClick = { amount.toDoubleOrNull()?.let(onSubmit) },
                enabled = (amount.toDoubleOrNull() ?: 0.0) > 0) { Text("Confirm") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}
