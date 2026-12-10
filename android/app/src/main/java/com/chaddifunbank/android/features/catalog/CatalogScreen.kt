package com.chaddifunbank.android.features.catalog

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
import com.chaddifunbank.android.core.AutopayDto
import com.chaddifunbank.android.core.LoansData
import com.chaddifunbank.android.core.PiggyBankDto
import com.chaddifunbank.android.core.ProductDto
import com.chaddifunbank.android.core.TicketDto
import com.chaddifunbank.android.core.VoucherDto
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.components.StatusPill
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun CatalogScreen(viewModel: AppViewModel, kind: String, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var success by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var products by remember { mutableStateOf<List<ProductDto>>(emptyList()) }
    var tickets by remember { mutableStateOf<List<TicketDto>>(emptyList()) }
    var vouchers by remember { mutableStateOf<List<VoucherDto>>(emptyList()) }
    var loans by remember { mutableStateOf(LoansData()) }
    var savings by remember { mutableStateOf<List<PiggyBankDto>>(emptyList()) }
    var autopay by remember { mutableStateOf<List<AutopayDto>>(emptyList()) }
    var dialog by remember { mutableStateOf<String?>(null) }
    var selectedId by remember { mutableStateOf(0) }

    LaunchedEffect(kind, refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        error = null
        runCatching {
            when (kind) {
                "products" -> products = viewModel.repository.products()
                "tickets" -> tickets = viewModel.repository.tickets()
                "vouchers" -> vouchers = viewModel.repository.vouchers()
                "loans" -> loans = viewModel.repository.loans()
                "savings" -> savings = viewModel.repository.piggyBanks()
                "autopay" -> autopay = viewModel.repository.autopay()
            }
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar(
            title = when (kind) {
                "products" -> "Marketplace"
                "tickets" -> "Tickets"
                "vouchers" -> "Vouchers"
                "loans" -> "Loans"
                "savings" -> "Piggy banks"
                else -> "Autopay"
            },
            onBack = onBack,
        )
        when {
            loading -> LoadingPane()
            error != null -> ErrorPane(error!!) { refresh++ }
            else -> Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
            ) {
                error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
                success?.let {
                    Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp))
                }
                when (kind) {
                    "products" -> {
                        if (products.isEmpty()) EmptyPane("No products listed")
                        products.forEach { product ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column(Modifier.weight(1f)) {
                                        Text(product.name, style = MaterialTheme.typography.titleMedium)
                                        Text(product.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.bodySmall)
                                        Text("${product.quantity} in stock · ${product.category}",
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.labelSmall)
                                    }
                                    Column(horizontalAlignment = androidx.compose.ui.Alignment.End) {
                                        Text(formatMoney(product.price), color = CfbGold,
                                            style = MaterialTheme.typography.titleMedium)
                                        Row {
                                            TextButton(onClick = {
                                                scope.launch {
                                                    busy = true
                                                    runCatching { viewModel.repository.addToCart(product.id, 1) }
                                                        .onSuccess { success = "Added to cart" }
                                                        .onFailure { error = it.message }
                                                    busy = false
                                                }
                                            }) { Text("Cart") }
                                            TextButton(onClick = {
                                                selectedId = product.id; dialog = "product"
                                            }) { Text("Buy") }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    "tickets" -> {
                        if (tickets.isEmpty()) EmptyPane("No tickets available")
                        tickets.forEach { ticket ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column(Modifier.weight(1f)) {
                                        Text(ticket.name, style = MaterialTheme.typography.titleMedium)
                                        Text(ticket.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.bodySmall)
                                    }
                                    Column(horizontalAlignment = androidx.compose.ui.Alignment.End) {
                                        Text(formatMoney(ticket.price), color = CfbGold)
                                        TextButton(onClick = {
                                            selectedId = ticket.id; dialog = "ticket"
                                        }) { Text("Buy") }
                                    }
                                }
                            }
                        }
                    }
                    "vouchers" -> {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            CfbButton("Redeem voucher", { dialog = "voucher" }, Modifier.weight(1f))
                            CfbButton("Create voucher", { dialog = "createVoucher" }, Modifier.weight(1f))
                        }
                        Spacer(Modifier.height(8.dp))
                        if (vouchers.isEmpty()) EmptyPane("No vouchers yet")
                        vouchers.forEach { voucher ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column {
                                        Text(voucher.code, style = MaterialTheme.typography.titleMedium)
                                        Text(formatMoney(voucher.amount), color = CfbGold)
                                    }
                                    StatusPill(if (voucher.isRedeemed) "redeemed" else "active")
                                }
                            }
                        }
                    }
                    "loans" -> {
                        SectionTitle("Loan products")
                        loans.types.forEach { type ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column(Modifier.weight(1f)) {
                                        Text(type.name, style = MaterialTheme.typography.titleMedium)
                                        Text(type.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.bodySmall)
                                        Text("${formatMoney(type.minAmount)} – ${formatMoney(type.maxAmount)} · ${type.interestRate}%",
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.labelSmall)
                                    }
                                    TextButton(onClick = {
                                        selectedId = type.id; dialog = "loan"
                                    }) { Text("Apply") }
                                }
                            }
                        }
                        SectionTitle("My applications")
                        loans.applications.forEach { application ->
                            Row(Modifier.fillMaxWidth().padding(vertical = 6.dp),
                                horizontalArrangement = Arrangement.SpaceBetween) {
                                Text("Application #${application.id} · ${formatMoney(application.amount)}")
                                StatusPill(application.status)
                            }
                        }
                        SectionTitle("Active loans")
                        loans.loans.forEach { loan ->
                            Row(Modifier.fillMaxWidth().padding(vertical = 6.dp),
                                horizontalArrangement = Arrangement.SpaceBetween) {
                                Text("Loan #${loan.id} · outstanding ${formatMoney(loan.outstandingBalance)}")
                                StatusPill(loan.status)
                            }
                        }
                    }
                    "savings" -> {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            CfbButton("New goal", { dialog = "goal" }, Modifier.weight(1f))
                        }
                        Spacer(Modifier.height(8.dp))
                        if (savings.isEmpty()) EmptyPane("No savings goals yet")
                        savings.forEach { goal ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Column {
                                        Text(goal.name, style = MaterialTheme.typography.titleMedium)
                                        Text("${formatMoney(goal.balance)} of ${formatMoney(goal.targetAmount)}",
                                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                    TextButton(onClick = {
                                        selectedId = goal.id; dialog = "goalAdd"
                                    }) { Text("Add") }
                                }
                            }
                        }
                    }
                    else -> {
                        if (autopay.isEmpty()) EmptyPane("No autopay schedules")
                        autopay.forEach { schedule ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                                shape = RoundedCornerShape(16.dp),
                                modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp),
                            ) {
                                Column(Modifier.padding(14.dp)) {
                                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                        Text(schedule.name.ifBlank { "Autopay #${schedule.id}" },
                                            style = MaterialTheme.typography.titleMedium)
                                        StatusPill(schedule.status)
                                    }
                                    Text("${formatMoney(schedule.amount)} every ${schedule.intervalDays} days",
                                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    Row {
                                        TextButton(onClick = {
                                            scope.launch {
                                                busy = true
                                                runCatching {
                                                    viewModel.repository.autopayAction(schedule.id,
                                                        if (schedule.status == "active") "pause" else "resume")
                                                }.onSuccess { refresh++ }.onFailure { error = it.message }
                                                busy = false
                                            }
                                        }) { Text(if (schedule.status == "active") "Pause" else "Resume") }
                                        TextButton(onClick = {
                                            scope.launch {
                                                busy = true
                                                runCatching {
                                                    viewModel.repository.autopayAction(schedule.id, "cancel")
                                                }.onSuccess { refresh++ }.onFailure { error = it.message }
                                                busy = false
                                            }
                                        }) { Text("Cancel") }
                                    }
                                }
                            }
                        }
                    }
                }
                Spacer(Modifier.height(28.dp))
            }
        }
    }

    when (dialog) {
        "product" -> AmountDialog("Buy product", "Quantity", integer = true,
            onDismiss = { dialog = null },
            onSubmit = { value ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.buyProduct(selectedId, value.toInt()) }
                        .onSuccess { success = "Order placed"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "ticket" -> TextDialog("Buy ticket", "Attendee name",
            onDismiss = { dialog = null },
            onSubmit = { name ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.buyTicket(selectedId, name) }
                        .onSuccess { success = "Ticket booked"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "voucher" -> TextDialog("Redeem voucher", "Voucher code",
            onDismiss = { dialog = null },
            onSubmit = { code ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.redeemVoucher(code) }
                        .onSuccess { success = "Voucher redeemed"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "createVoucher" -> AmountDialog("Create voucher", "Amount",
            onDismiss = { dialog = null },
            onSubmit = { value ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.createVoucher(value, 30) }
                        .onSuccess { success = "Voucher created"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "loan" -> AmountDialog("Apply for loan", "Amount",
            onDismiss = { dialog = null },
            onSubmit = { value ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.applyLoan(selectedId, value, 12) }
                        .onSuccess { success = "Application submitted"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "goal" -> TextDialog("New savings goal", "Goal name",
            onDismiss = { dialog = null },
            onSubmit = { name ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.createPiggyBank(name, 1000.0) }
                        .onSuccess { success = "Goal created"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
        "goalAdd" -> AmountDialog("Add to goal", "Amount",
            onDismiss = { dialog = null },
            onSubmit = { value ->
                scope.launch {
                    busy = true
                    runCatching { viewModel.repository.addToPiggyBank(selectedId, value) }
                        .onSuccess { success = "Added to goal"; dialog = null; refresh++ }
                        .onFailure { error = it.message }
                    busy = false
                }
            })
    }
}

@Composable
private fun AmountDialog(
    title: String,
    label: String,
    integer: Boolean = false,
    onDismiss: () -> Unit,
    onSubmit: (Double) -> Unit,
) {
    var value by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            CfbTextField(value, { value = it }, label,
                keyboardType = if (integer) KeyboardType.Number else KeyboardType.Decimal)
        },
        confirmButton = {
            TextButton(onClick = {
                value.toDoubleOrNull()?.let(onSubmit)
            }, enabled = (value.toDoubleOrNull() ?: 0.0) > 0) { Text("Confirm") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun TextDialog(
    title: String,
    label: String,
    onDismiss: () -> Unit,
    onSubmit: (String) -> Unit,
) {
    var value by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = { CfbTextField(value, { value = it }, label) },
        confirmButton = {
            TextButton(onClick = { onSubmit(value) }, enabled = value.isNotBlank()) { Text("Confirm") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}
