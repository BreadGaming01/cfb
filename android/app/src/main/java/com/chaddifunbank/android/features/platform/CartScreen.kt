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
fun CartScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var cart by remember { mutableStateOf(CartDto()) }
    var orders by remember { mutableStateOf<List<OrderDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var checkoutOpen by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            cart = viewModel.repository.cart()
            orders = viewModel.repository.orders()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Shopping cart", onBack = onBack)
        if (loading) { LoadingPane(label = "Loading cart..."); return@Column }
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(tab == 0, { tab = 0 }, label = { Text("Cart") })
            FilterChip(tab == 1, { tab = 1 }, label = { Text("Orders") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            if (tab == 0) {
                if (cart.items.isEmpty()) EmptyPane("Your cart is empty", "Add products from the marketplace.")
                cart.items.forEach { item ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f)) {
                                Text(item.name, style = MaterialTheme.typography.titleMedium)
                                Text("${formatMoney(item.price)} × ${item.quantity}", color = CfbGold)
                                Text("Line total ${formatMoney(item.total)}", style = MaterialTheme.typography.labelSmall)
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                Row {
                                    TextButton(onClick = {
                                        scope.launch {
                                            runCatching { viewModel.repository.updateCartItem(item.id, item.quantity + 1) }
                                                .onSuccess { refresh++ }.onFailure { error = it.message }
                                        }
                                    }) { Text("+") }
                                    TextButton(onClick = {
                                        scope.launch {
                                            runCatching {
                                                if (item.quantity <= 1) viewModel.repository.removeCartItem(item.id)
                                                else viewModel.repository.updateCartItem(item.id, item.quantity - 1)
                                            }.onSuccess { refresh++ }.onFailure { error = it.message }
                                        }
                                    }) { Text("-") }
                                }
                                TextButton(onClick = {
                                    scope.launch {
                                        runCatching { viewModel.repository.removeCartItem(item.id) }
                                            .onSuccess { refresh++ }.onFailure { error = it.message }
                                    }
                                }) { Text("Remove") }
                            }
                        }
                    }
                }
                if (cart.items.isNotEmpty()) {
                    SectionTitle("Summary")
                    InfoRow("Subtotal", formatMoney(cart.subtotal))
                    InfoRow("Shopping charges (18%)", formatMoney(cart.shoppingCharge))
                    InfoRow("Total", formatMoney(cart.total), CfbGold)
                    CfbButton("Checkout", { checkoutOpen = true })
                }
            } else {
                if (orders.isEmpty()) EmptyPane("No orders yet")
                orders.forEach { order ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column {
                                Text("Order #${order.id}", style = MaterialTheme.typography.titleMedium)
                                Text("${order.quantity} item(s) · ${formatMoney(order.amount)}", color = CfbGold)
                                Text(formatDate(order.orderDate), style = MaterialTheme.typography.labelSmall)
                            }
                            StatusPill(order.status)
                        }
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }

    if (checkoutOpen) CheckoutDialog({ checkoutOpen = false }) { source, card, pin ->
        scope.launch {
            runCatching { viewModel.repository.checkoutCart(source, card, pin) }
                .onSuccess { message = "Payment successful"; checkoutOpen = false; refresh++ }
                .onFailure { error = it.message }
        }
    }
}

@Composable
private fun CheckoutDialog(onDismiss: () -> Unit, onCheckout: (String, String, String) -> Unit) {
    var source by remember { mutableStateOf("balance") }
    var card by remember { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Checkout") }, text = {
        Column {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("balance", "debit", "prepaid", "credit").forEach { option ->
                    FilterChip(source == option, { source = option }, label = { Text(option) })
                }
            }
            if (source != "balance") {
                CfbTextField(card, { card = it }, "Card number", keyboardType = KeyboardType.Number)
                CfbTextField(pin, { pin = it }, "Card PIN", keyboardType = KeyboardType.NumberPassword, password = true)
            }
        }
    }, confirmButton = { TextButton(onClick = { onCheckout(source, card, pin) }) { Text("Pay") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}
