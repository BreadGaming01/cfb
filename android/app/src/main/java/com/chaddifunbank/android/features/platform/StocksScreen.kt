package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun StocksScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var stocks by remember { mutableStateOf<List<StockDto>>(emptyList()) }
    var portfolio by remember { mutableStateOf(StockPortfolioDto()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var selected by remember { mutableStateOf<StockCompanyDto?>(null) }
    var createOpen by remember { mutableStateOf(false) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            stocks = viewModel.repository.stocks()
            portfolio = viewModel.repository.stockPortfolio()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Stock market", onBack = onBack, actions = {
            TextButton(onClick = { createOpen = true }) { Text("New company") }
        })
        when {
            loading -> LoadingPane(label = "Loading market...")
            error != null && stocks.isEmpty() -> ErrorPane(error!!) { refresh++ }
            else -> Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
                message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
                error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
                Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    shape = RoundedCornerShape(20.dp), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp)) {
                        Text("Your portfolio", style = MaterialTheme.typography.titleMedium)
                        Text(formatMoney(portfolio.totalValue), style = MaterialTheme.typography.headlineSmall, color = CfbGold)
                        InfoRow("Invested", formatMoney(portfolio.totalInvested))
                        InfoRow("Profit / loss", formatMoney(portfolio.totalPnl),
                            if (portfolio.totalPnl >= 0) CfbMint else MaterialTheme.colorScheme.error)
                    }
                }
                SectionTitle("Companies")
                if (stocks.isEmpty()) EmptyPane("No companies yet", "Create the first company.")
                stocks.forEach { stock ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f)) {
                                Text("${stock.symbol} · ${stock.name}", style = MaterialTheme.typography.titleMedium)
                                Text("Owner ${stock.owner ?: "—"} · ${stock.totalShares} shares",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                                Text("You hold ${stock.myShares} shares", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelSmall)
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                Text(formatMoney(stock.price), color = CfbGold)
                                Text("${if (stock.changePct >= 0) "+" else ""}${stock.changePct}%",
                                    color = if (stock.changePct >= 0) CfbMint else MaterialTheme.colorScheme.error,
                                    style = MaterialTheme.typography.labelSmall)
                                TextButton(onClick = {
                                    scope.launch {
                                        runCatching { viewModel.repository.stockCompany(stock.id) }
                                            .onSuccess { selected = it }.onFailure { error = it.message }
                                    }
                                }) { Text("Open") }
                            }
                        }
                    }
                }
                Spacer(Modifier.height(20.dp))
            }
        }
    }

    if (createOpen) CreateCompanyDialog({ createOpen = false }) { name, symbol, desc, shares ->
        scope.launch {
            runCatching { viewModel.repository.createCompany(name, symbol, desc, shares) }
                .onSuccess { createOpen = false; message = "Company created"; refresh++ }
                .onFailure { error = it.message }
        }
    }
    selected?.let { company ->
        StockDetailDialog(company, { selected = null },
            onAction = { action, shares, price ->
                scope.launch {
                    runCatching {
                        when (action) {
                            "buy" -> viewModel.repository.buyStock(company.id, shares)
                            "sell" -> viewModel.repository.sellStock(company.id, shares)
                            else -> viewModel.repository.listStock(company.id, shares, price)
                        }
                    }.onSuccess {
                        message = "Order completed"; selected = viewModel.repository.stockCompany(company.id); refresh++
                    }.onFailure { error = it.message }
                }
            },
            onOrderBuy = { id, shares -> scope.launch {
                runCatching { viewModel.repository.buyStockOrder(id, shares) }
                    .onSuccess { selected = viewModel.repository.stockCompany(company.id); refresh++ }
                    .onFailure { error = it.message }
            } },
            onOrderCancel = { id -> scope.launch {
                runCatching { viewModel.repository.cancelStockOrder(id) }
                    .onSuccess { selected = viewModel.repository.stockCompany(company.id); refresh++ }
                    .onFailure { error = it.message }
            } })
    }
}

@Composable
private fun CreateCompanyDialog(onDismiss: () -> Unit, onSubmit: (String, String, String, Int) -> Unit) {
    var name by remember { mutableStateOf("") }
    var symbol by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var shares by remember { mutableStateOf("1000") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Create a company") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            CfbTextField(name, { name = it }, "Company name")
            Spacer(Modifier.height(8.dp))
            CfbTextField(symbol, { symbol = it.uppercase() }, "Symbol (2-5 letters)")
            Spacer(Modifier.height(8.dp))
            CfbTextField(description, { description = it }, "Description")
            Spacer(Modifier.height(8.dp))
            CfbTextField(shares, { shares = it }, "Shares to issue", keyboardType = KeyboardType.Number)
        }
    }, confirmButton = { TextButton(onClick = { onSubmit(name, symbol, description, shares.toIntOrNull() ?: 0) }) { Text("Create") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}

@Composable
private fun StockDetailDialog(company: StockCompanyDto, onDismiss: () -> Unit,
                              onAction: (String, Int, Double) -> Unit,
                              onOrderBuy: (Int, Int) -> Unit, onOrderCancel: (Int) -> Unit) {
    var shares by remember { mutableStateOf("1") }
    var price by remember { mutableStateOf(company.price.toString()) }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("${company.symbol} · ${company.name}") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            InfoRow("Price", formatMoney(company.price))
            InfoRow("Market cap", formatMoney(company.marketCap))
            InfoRow("Owner", company.owner ?: "—")
            InfoRow("Your shares", company.myShares.toString())
            InfoRow("Public float", company.publicFloat.toString())
            Text(company.description, style = MaterialTheme.typography.bodySmall)
            Spacer(Modifier.height(8.dp))
            CfbTextField(shares, { shares = it }, "Shares", keyboardType = KeyboardType.Number)
            CfbTextField(price, { price = it }, "Ask price", keyboardType = KeyboardType.Decimal)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                TextButton(onClick = { onAction("buy", shares.toIntOrNull() ?: 0, 0.0) }) { Text("Buy") }
                TextButton(onClick = { onAction("sell", shares.toIntOrNull() ?: 0, 0.0) }) { Text("Sell") }
                TextButton(onClick = { onAction("list", shares.toIntOrNull() ?: 0, price.toDoubleOrNull() ?: 0.0) }) { Text("List") }
            }
            if (company.orders.isNotEmpty()) {
                SectionTitle("Sell orders")
                company.orders.forEach { order ->
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${order.shares} @ ${formatMoney(order.pricePerShare)}")
                        Row {
                            TextButton(onClick = { onOrderBuy(order.id, order.shares) }) { Text("Buy") }
                            TextButton(onClick = { onOrderCancel(order.id) }) { Text("Cancel") }
                        }
                    }
                }
            }
            if (company.holders.isNotEmpty()) {
                SectionTitle("Holders")
                company.holders.take(8).forEach { holder -> InfoRow(holder.username, "${holder.shares} (${holder.pct}%)") }
            }
        }
    }, confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}
