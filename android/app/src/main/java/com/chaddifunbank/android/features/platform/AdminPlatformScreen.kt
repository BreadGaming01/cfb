package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

@Composable
fun AdminPlatformScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    var cards by remember { mutableStateOf<List<AdminCardDto>>(emptyList()) }
    var identities by remember { mutableStateOf<List<AdminIdentityRowDto>>(emptyList()) }
    var summary by remember { mutableStateOf<JsonObject?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var bulkOpen by remember { mutableStateOf(false) }

    LaunchedEffect(tab, refresh, session.user?.id) {
        if (session.user?.isAdmin != true) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            when (tab) {
                0 -> cards = viewModel.repository.adminCards()
                1 -> identities = viewModel.repository.adminIdentity()
                else -> summary = viewModel.repository.adminBulkSummary()
            }
        }.onFailure { error = it.message }
        loading = false
    }

    if (session.user?.isAdmin != true) {
        ErrorPane("Administrator access required") {}
        return
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Admin operations", onBack = onBack)
        TabRow(selectedTabIndex = tab) {
            Tab(tab == 0, { tab = 0 }, text = { Text("Cards") })
            Tab(tab == 1, { tab = 1 }, text = { Text("Identity") })
            Tab(tab == 2, { tab = 2 }, text = { Text("Bulk") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            when {
                loading -> Text("Loading...")
                tab == 0 -> {
                    if (cards.isEmpty()) EmptyPane("No cards issued")
                    cards.forEach { card ->
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                            Column(Modifier.padding(12.dp)) {
                                Text("${card.type.replaceFirstChar { it.uppercase() }} ${card.cardNumber}",
                                    style = MaterialTheme.typography.titleMedium)
                                Text(card.holder ?: "—", color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text("User ${card.userId} · ${card.status}", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
                tab == 1 -> {
                    if (identities.isEmpty()) EmptyPane("No users")
                    identities.forEach { row ->
                        Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                            shape = RoundedCornerShape(14.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                            Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                                Column(Modifier.weight(1f)) {
                                    Text(row.user.username, style = MaterialTheme.typography.titleMedium)
                                    Text(row.user.email ?: "", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.bodySmall)
                                    Text(row.card?.cardNumber ?: "No identity card",
                                        style = MaterialTheme.typography.labelSmall)
                                }
                                TextButton(onClick = {
                                    scope.launch {
                                        runCatching { viewModel.repository.adminGenerateIdentity(row.user.id, true) }
                                            .onSuccess { message = "Identity generated"; refresh++ }
                                            .onFailure { error = it.message }
                                    }
                                }) { Text(if (row.card == null) "Generate" else "Regenerate") }
                            }
                        }
                    }
                }
                else -> {
                    CfbButton("Generate accounts", { bulkOpen = true })
                    Spacer(Modifier.height(8.dp))
                    summary?.let { Text(it.toString().take(1200), style = MaterialTheme.typography.bodySmall) }
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }

    if (bulkOpen) BulkAccountsDialog({ bulkOpen = false }) { count, prefix, balance ->
        scope.launch {
            runCatching { viewModel.repository.adminBulkAccounts(count, prefix, balance) }
                .onSuccess { summary = it; message = "Bulk accounts created"; bulkOpen = false; refresh++ }
                .onFailure { error = it.message }
        }
    }
}

@Composable
private fun BulkAccountsDialog(onDismiss: () -> Unit, onSubmit: (Int, String, Double) -> Unit) {
    var count by remember { mutableStateOf("10") }
    var prefix by remember { mutableStateOf("bulk") }
    var balance by remember { mutableStateOf("0") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Generate accounts") }, text = {
        Column {
            CfbTextField(count, { count = it }, "How many", keyboardType = KeyboardType.Number)
            CfbTextField(prefix, { prefix = it }, "Username prefix")
            CfbTextField(balance, { balance = it }, "Opening balance", keyboardType = KeyboardType.Decimal)
            Text("Credentials are available once in the admin credentials report.",
                style = MaterialTheme.typography.labelSmall)
        }
    }, confirmButton = {
        TextButton(onClick = {
            onSubmit(count.toIntOrNull() ?: 0, prefix, balance.toDoubleOrNull() ?: 0.0)
        }) { Text("Generate") }
    }, dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}
