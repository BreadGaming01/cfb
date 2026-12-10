package com.chaddifunbank.android.features.chat

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Send
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.ConversationDto
import com.chaddifunbank.android.core.MessageDto
import com.chaddifunbank.android.core.UserDto
import com.chaddifunbank.android.core.formatDate
import com.chaddifunbank.android.ui.components.CfbTextField
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.EmptyPane
import com.chaddifunbank.android.ui.components.ErrorBanner
import com.chaddifunbank.android.ui.components.ErrorPane
import com.chaddifunbank.android.ui.components.LoadingPane
import com.chaddifunbank.android.ui.theme.CfbCyan
import kotlinx.coroutines.launch

@Composable
fun ConversationsScreen(
    viewModel: AppViewModel,
    onBack: () -> Unit,
    onOpenChat: (Int) -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    var items by remember { mutableStateOf<List<ConversationDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true
        runCatching { viewModel.repository.conversations() }
            .onSuccess { items = it }
            .onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Messages", onBack = onBack)
        when {
            loading -> LoadingPane()
            error != null && items.isEmpty() -> ErrorPane(error!!) { refresh++ }
            items.isEmpty() -> EmptyPane("No conversations",
                "Open a customer's profile from the web app to start a chat.")
            else -> LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
            ) {
                items(items, key = { it.user?.id ?: it.createdAt ?: "conversation" }) { conversation ->
                    val user = conversation.user
                    Surface(
                        onClick = { user?.let { onOpenChat(it.id) } },
                        color = MaterialTheme.colorScheme.surface,
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                    ) {
                        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(user?.username ?: "Unknown user",
                                    style = MaterialTheme.typography.titleMedium)
                                Text(conversation.lastMessage?.content ?: "No messages yet",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 1,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                            if (conversation.unreadCount > 0) {
                                Text("${conversation.unreadCount}", color = CfbCyan)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ChatScreen(
    viewModel: AppViewModel,
    userId: Int,
    onBack: () -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var messages by remember { mutableStateOf<List<MessageDto>>(emptyList()) }
    var other by remember { mutableStateOf<UserDto?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var text by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }
    val listState = rememberLazyListState()

    suspend fun reload() {
        runCatching { viewModel.repository.messages(userId) }
            .onSuccess {
                messages = it.messages
                other = it.otherUser
                error = null
            }.onFailure { error = it.message }
    }

    LaunchedEffect(userId, session.user?.id) {
        loading = true
        reload()
        loading = false
    }
    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.size - 1)
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar(other?.username ?: "Chat", onBack = onBack)
        when {
            loading -> LoadingPane()
            error != null && messages.isEmpty() -> ErrorPane(error!!) { scope.launch { reload() } }
            else -> {
                LazyColumn(
                    Modifier.weight(1f).fillMaxWidth(),
                    state = listState,
                    contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    items(messages, key = { it.id }) { message ->
                        val mine = message.senderId == session.user?.id
                        Row(
                            Modifier.fillMaxWidth(),
                            horizontalArrangement = if (mine) Arrangement.End else Arrangement.Start,
                        ) {
                            Surface(
                                color = if (mine) CfbCyan.copy(alpha = 0.22f)
                                else MaterialTheme.colorScheme.surface,
                                shape = RoundedCornerShape(
                                    topStart = 16.dp, topEnd = 16.dp,
                                    bottomStart = if (mine) 16.dp else 4.dp,
                                    bottomEnd = if (mine) 4.dp else 16.dp,
                                ),
                                modifier = Modifier.fillMaxWidth(0.8f),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Text(message.content)
                                    Text(formatDate(message.createdAtIst ?: message.createdAt),
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        style = MaterialTheme.typography.labelSmall)
                                }
                            }
                        }
                    }
                    if (error != null) {
                        item { ErrorBanner(error!!, onDismiss = { error = null }) }
                    }
                }
                Row(
                    Modifier.fillMaxWidth().padding(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CfbTextField(
                        value = text,
                        onValueChange = { text = it },
                        label = "Message",
                        modifier = Modifier.weight(1f),
                        keyboardType = KeyboardType.Text,
                    )
                    IconButton(
                        onClick = {
                            if (text.isNotBlank()) {
                                scope.launch {
                                    sending = true
                                    val value = text.trim()
                                    runCatching { viewModel.repository.sendMessage(userId, value) }
                                        .onSuccess {
                                            text = ""
                                            reload()
                                        }.onFailure { error = it.message }
                                    sending = false
                                }
                            }
                        },
                        enabled = text.isNotBlank() && !sending,
                    ) {
                        Icon(Icons.Outlined.Send, contentDescription = "Send", tint = CfbCyan)
                    }
                }
            }
        }
    }
}
