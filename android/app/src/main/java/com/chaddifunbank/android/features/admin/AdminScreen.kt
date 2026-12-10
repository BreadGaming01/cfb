package com.chaddifunbank.android.features.admin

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
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Search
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AdminSummaryDto
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.UserDto
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.SectionTitle
import com.chaddifunbank.android.ui.components.StatusPill
import com.chaddifunbank.android.ui.theme.CfbCyan
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun AdminScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var summary by remember { mutableStateOf<AdminSummaryDto?>(null) }
    var users by remember { mutableStateOf<List<UserDto>>(emptyList()) }
    var query by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var success by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var selectedUser by remember { mutableStateOf<UserDto?>(null) }
    var showReset by remember { mutableStateOf(false) }
    var showHidden by remember { mutableStateOf(false) }

    LaunchedEffect(tab, refresh, session.user?.id) {
        if (session.user?.isAdmin != true) {
            error = "Administrator privileges required"
            loading = false
            return@LaunchedEffect
        }
        loading = true
        runCatching {
            if (tab == 0) {
                summary = viewModel.repository.adminSummary()
            } else {
                users = viewModel.repository.adminUsers(query)
            }
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Administrator", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("Overview") })
            Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Users") })
            Tab(selected = tab == 2, onClick = { tab = 2 }, text = { Text("Tools") })
        }
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        ) {
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            success?.let { Text(it, color = CfbMint); Spacer(Modifier.height(8.dp)) }
            when (tab) {
                0 -> {
                    val data = summary
                    if (loading) Text("Loading...") else if (data == null) {
                        Text("No summary available", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    } else {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            AdminStat("Users", "${data.users}", Modifier.weight(1f))
                            AdminStat("Frozen", "${data.frozenUsers}", Modifier.weight(1f))
                            AdminStat("Transactions", "${data.transactions}", Modifier.weight(1f))
                        }
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            AdminStat("Bank balance", formatMoney(data.totalBalance), Modifier.weight(1f))
                            AdminStat("Volume", formatMoney(data.transactionVolume), Modifier.weight(1f))
                        }
                        Spacer(Modifier.height(12.dp))
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(18.dp)) {
                            Column(Modifier.padding(16.dp)) {
                                Text("Pending work", style = MaterialTheme.typography.titleMedium)
                                Text("Card requests: ${data.pendingCardRequests}")
                                Text("Loan applications: ${data.pendingLoanApplications}")
                                Text("Reports: ${data.pendingReports}")
                                Text("Hidden-money entries: ${data.hiddenMoneyEntries} · " +
                                    formatMoney(data.hiddenMoneyTotal), color = CfbGold)
                            }
                        }
                    }
                }
                1 -> {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        CfbTextField(query, { query = it }, "Search users",
                            modifier = Modifier.weight(1f), leadingIcon = Icons.Outlined.Search)
                        TextButton(onClick = { refresh++ }) { Text("Find") }
                    }
                    Spacer(Modifier.height(6.dp))
                    if (loading) Text("Loading...")
                    users.forEach { user ->
                        Card(
                            onClick = { selectedUser = user },
                            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(16.dp),
                            modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        ) {
                            Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                Column(Modifier.weight(1f)) {
                                    Text(user.username + if (user.isAdmin) "  ·  admin" else "",
                                        style = MaterialTheme.typography.titleMedium)
                                    Text(user.email ?: user.accountNumber,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.bodySmall)
                                    Text(formatMoney(user.balance), color = CfbMint)
                                }
                                StatusPill(if (user.isFrozen) "frozen" else "active")
                            }
                        }
                    }
                    if (!loading && users.isEmpty()) Text("No users found")
                }
                else -> {
                    SectionTitle("Hidden money")
                    Text("Credits are written to the ledger and the hidden-money audit. " +
                        "Only administrators can view this tool.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodySmall)
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Credit a user", { showHidden = true })
                    Spacer(Modifier.height(18.dp))
                    SectionTitle("Database reset")
                    Text("Removes all customers, cards, transactions and game data. " +
                        "Administrators are preserved, the database is backed up first, " +
                        "and a confirmation + password are required.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodySmall)
                    Spacer(Modifier.height(8.dp))
                    CfbButton("Reset the bank", { showReset = true })
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }

    selectedUser?.let { user ->
        AdminUserDialog(
            user = user,
            onDismiss = { selectedUser = null },
            onAction = { action, amount, text ->
                scope.launch {
                    runCatching {
                        when (action) {
                            "deposit" -> viewModel.repository.adminDeposit(user.id, amount)
                            "withdraw" -> viewModel.repository.adminWithdraw(user.id, amount)
                            "freeze" -> viewModel.repository.adminFreeze(user.id)
                            "notice" -> viewModel.repository.adminNotice(
                                user.id, "Message from the bank", text
                            )
                            "delete" -> viewModel.repository.adminDeleteUser(user.id)
                        }
                    }.onSuccess {
                        success = "Action completed"
                        selectedUser = null
                        refresh++
                    }.onFailure { error = it.message }
                }
            },
        )
    }

    if (showReset) {
        ResetDialog(
            onDismiss = { showReset = false },
            onConfirm = { password ->
                scope.launch {
                    runCatching { viewModel.repository.adminReset(password) }
                        .onSuccess {
                            success = "Database reset. ${it.administratorsPreserved} administrator(s) preserved."
                            showReset = false
                            refresh++
                            viewModel.refreshUser()
                        }
                        .onFailure { error = it.message }
                }
            },
        )
    }

    if (showHidden) {
        HiddenMoneyDialog(
            users = users,
            onDismiss = { showHidden = false },
            onConfirm = { userId, amount, reason ->
                scope.launch {
                    runCatching { viewModel.repository.creditHiddenMoney(userId, amount, reason) }
                        .onSuccess {
                            success = "Credited ${formatMoney(amount)}"
                            showHidden = false
                            refresh++
                        }
                        .onFailure { error = it.message }
                }
            },
        )
    }
}

@Composable
private fun AdminStat(label: String, value: String, modifier: Modifier = Modifier) {
    Card(modifier = modifier, shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(14.dp)) {
            Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall)
            Text(value, color = CfbCyan, style = MaterialTheme.typography.titleMedium)
        }
    }
}

@Composable
private fun AdminUserDialog(
    user: UserDto,
    onDismiss: () -> Unit,
    onAction: (String, Double, String) -> Unit,
) {
    var amount by remember { mutableStateOf("") }
    var text by remember { mutableStateOf("") }
    var confirmDelete by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(user.username) },
        text = {
            Column {
                Text("Balance ${formatMoney(user.balance)}")
                Text(user.accountNumber, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(8.dp))
                CfbTextField(amount, { amount = it }, "Amount (deposit / withdraw)",
                    keyboardType = KeyboardType.Decimal)
                Spacer(Modifier.height(8.dp))
                CfbTextField(text, { text = it }, "Notice text")
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton(onClick = {
                        amount.toDoubleOrNull()?.let { onAction("deposit", it, text) }
                    }) { Text("Deposit") }
                    TextButton(onClick = {
                        amount.toDoubleOrNull()?.let { onAction("withdraw", it, text) }
                    }) { Text("Withdraw") }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    TextButton(onClick = { onAction("freeze", 0.0, text) }) {
                        Text(if (user.isFrozen) "Unfreeze" else "Freeze")
                    }
                    TextButton(onClick = { onAction("notice", 0.0, text) },
                        enabled = text.isNotBlank()) { Text("Send notice") }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                if (confirmDelete) onAction("delete", 0.0, text) else confirmDelete = true
            }) {
                androidx.compose.material3.Icon(Icons.Outlined.Delete, contentDescription = null)
                Text(if (confirmDelete) "Confirm delete" else "Delete")
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Close") } },
    )
}

@Composable
private fun ResetDialog(onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    var password by remember { mutableStateOf("") }
    var confirmation by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Reset the entire bank?") },
        text = {
            Column {
                Text("This cannot be undone. A backup is created first. " +
                    "Type RESET and enter your administrator password.")
                Spacer(Modifier.height(8.dp))
                CfbTextField(confirmation, { confirmation = it }, "Type RESET")
                Spacer(Modifier.height(8.dp))
                CfbTextField(password, { password = it }, "Administrator password",
                    password = true, leadingIcon = Icons.Outlined.Lock)
            }
        },
        confirmButton = {
            TextButton(onClick = { onConfirm(password) },
                enabled = confirmation.uppercase() == "RESET" && password.isNotBlank()) {
                Text("Reset")
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun HiddenMoneyDialog(
    users: List<UserDto>,
    onDismiss: () -> Unit,
    onConfirm: (Int, Double, String) -> Unit,
) {
    var userId by remember { mutableStateOf("") }
    var amount by remember { mutableStateOf("") }
    var reason by remember { mutableStateOf("Administrative credit") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Credit hidden money") },
        text = {
            Column {
                Text("Use a user ID from the Users tab. This is an audited administrative credit.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(8.dp))
                CfbTextField(userId, { userId = it.filter(Char::isDigit) }, "User ID",
                    keyboardType = KeyboardType.Number)
                Spacer(Modifier.height(8.dp))
                CfbTextField(amount, { amount = it }, "Amount", keyboardType = KeyboardType.Decimal)
                Spacer(Modifier.height(8.dp))
                CfbTextField(reason, { reason = it }, "Reason")
                if (users.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    Text("Recent users: " + users.take(4).joinToString { "${it.id}:${it.username}" },
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.labelSmall)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                val id = userId.toIntOrNull()
                val value = amount.toDoubleOrNull()
                if (id != null && value != null) onConfirm(id, value, reason)
            }, enabled = (userId.toIntOrNull() != null) && (amount.toDoubleOrNull() ?: 0.0) > 0) {
                Text("Credit")
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}
