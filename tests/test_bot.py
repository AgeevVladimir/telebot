import pytest
import asyncio
import sys
import os
from unittest.mock import AsyncMock, Mock, patch, MagicMock
from datetime import datetime, timezone

# Add the project root to the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import responses
import spendings
import main


class TestIncomeRouting:
    def test_income_message_preserves_pending_expenses(self):
        transaction_time = datetime(2026, 8, 31, 22, 30, tzinfo=timezone.utc)
        update = Mock()
        update.effective_chat.id = main.ALLOWED_CHAT_IDS[0]
        update.effective_user.id = 42
        update.message.text = ' +5000 Вовчик зарплата '
        update.message.date = transaction_time
        update.message.reply_text = AsyncMock()
        context = Mock()
        context.user_data = {'pending_42': [('10 coffee', 5)]}

        with patch('spendings.save_income', return_value='Income saved successfully.') as save_income, \
             patch('spendings.update_last_spending_category') as update_category:
            asyncio.run(main.handle_message(update, context))

        save_income.assert_called_once_with('+5000 Вовчик зарплата', transaction_time)
        update_category.assert_not_called()
        assert context.user_data == {'pending_42': [('10 coffee', 5)]}
        update.message.reply_text.assert_awaited_once()

    def test_income_then_pending_category(self):
        update = Mock()
        update.effective_chat.id = main.ALLOWED_CHAT_IDS[0]
        update.effective_user.id = 42
        update.message.text = '+12.50 Salary'
        update.message.date = datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc)
        update.message.reply_text = AsyncMock()
        context = Mock()
        context.user_data = {'pending_42': [('10 coffee', 5)]}

        with patch('spendings.get_sheet_service') as service, \
               patch('spendings.update_last_spending_category', return_value='Category updated for the spending') as category:
            asyncio.run(main.handle_message(update, context))
            update.message.text = '🛒 Продукты'
            asyncio.run(main.handle_message(update, context))

        assert service.return_value.values().append.call_args.kwargs['body']['values'] == [
            [2026, 'sep', '01.09.2026 12:00:00', 12.5, "'Salary"]
        ]
        category.assert_called_once_with('🛒 Продукты', 5)
        assert context.user_data['pending_42'] == []

    def test_unauthorized_income_is_ignored(self):
        update = Mock()
        update.effective_chat.id = 999999999999
        update.message.text = '+10 salary'

        with patch('responses.process_income') as income_handler:
            asyncio.run(main.handle_message(update, Mock()))

        income_handler.assert_not_called()

    def test_add_command_keeps_existing_handler(self):
        update = Mock()
        update.effective_chat.id = main.ALLOWED_CHAT_IDS[0]
        update.effective_user.id = 42
        update.message.reply_text = AsyncMock()
        context = Mock()
        context.args = ['+10', 'salary']
        context.user_data = {}

        with patch('responses.sample_responses', return_value='Unrecognized') as existing_handler, \
             patch('responses.process_income') as income_handler:
            asyncio.run(main.add_expense(update, context))

        existing_handler.assert_called_once_with('+10 salary', user_id=42, context_data=context.user_data)
        income_handler.assert_not_called()

    def test_non_income_message_uses_existing_handler(self):
        update = Mock()
        update.effective_chat.id = main.ALLOWED_CHAT_IDS[0]
        update.effective_user.id = 42
        update.message.text = '10 coffee'
        update.message.reply_text = AsyncMock()
        context = Mock()
        context.user_data = {}

        with patch('responses.sample_responses', return_value='Spending saved') as existing_handler, \
             patch('responses.process_income') as income_handler:
            asyncio.run(main.handle_message(update, context))

        existing_handler.assert_called_once_with('10 coffee', user_id=42, context_data=context.user_data)
        income_handler.assert_not_called()


class TestResponses:
    """Test cases for message processing in responses.py"""

    def test_keyboard_has_separate_cancel_buttons_and_no_cats(self):
        assert ['❌ Расход', '❌ Доход'] in main.keyboard
        assert '🐈‍⬛ Котики' not in [button for row in main.keyboard for button in row]
        assert '❌ Отмена' not in [button for row in main.keyboard for button in row]

    def test_sample_responses_empty_message(self):
        """Test handling of empty messages"""
        result = responses.sample_responses("")
        assert "Please send a valid text message" in result

    def test_sample_responses_whitespace_message(self):
        """Test handling of whitespace-only messages"""
        result = responses.sample_responses("   ")
        assert "Please send a non-empty message" in result

    def test_sample_responses_invalid_message_type(self):
        """Test handling of non-string messages"""
        result = responses.sample_responses(None)
        assert "Please send a valid text message" in result

    @patch('spendings.save_spending')
    def test_sample_responses_spending_input_valid(self, mock_save):
        """Test valid spending input processing"""
        mock_save.return_value = "Spending saved successfully"
        result = responses.sample_responses("10.50 coffee")
        mock_save.assert_called_once_with("10.50 coffee")
        assert "Spending saved successfully" in result

    @patch('spendings.save_spending')
    def test_sample_responses_spending_input_error(self, mock_save):
        """Test spending input with save error"""
        mock_save.side_effect = Exception("Save failed")
        result = responses.sample_responses("10.50 coffee")
        assert "Error saving spending" in result

    @pytest.mark.parametrize('command', ['❌ Расход', '❌ Отмена'])
    @patch('spendings.delete_last_spending')
    def test_sample_responses_cancel_command(self, mock_delete, command):
        """Test cancel command processing"""
        mock_delete.return_value = "Entry deleted"
        result = responses.sample_responses(command)
        mock_delete.assert_called_once()
        assert "Entry deleted" in result

    @patch('spendings.delete_last_spending')
    @patch('spendings.delete_last_income')
    def test_sample_responses_cancel_income(self, mock_income, mock_spending):
        mock_income.return_value = 'Income deleted'
        context = {'pending_42': [('10 coffee', 5)]}
        assert responses.sample_responses('❌ Доход', user_id=42, context_data=context) == 'Income deleted'
        mock_income.assert_called_once_with()
        mock_spending.assert_not_called()
        assert context['pending_42'] == [('10 coffee', 5)]

    @patch('spendings.update_last_spending_category', return_value='No spending to update')
    def test_missing_pending_spending_is_removed_from_queue(self, mock_update):
        context = {'pending_42': [('10 coffee', 5), ('20 food', 6)]}
        result = responses.sample_responses('🛒 Продукты', user_id=42, context_data=context)
        mock_update.assert_called_once_with('🛒 Продукты', 5)
        assert context['pending_42'] == [('20 food', 6)]
        assert 'no longer exists' in result
        assert '20 food' in result

    @patch('spendings.update_last_spending_category', return_value='Error updating category: API error')
    def test_pending_spending_is_preserved_on_update_error(self, mock_update):
        context = {'pending_42': [('10 coffee', 5)]}
        result = responses.sample_responses('🛒 Продукты', user_id=42, context_data=context)
        assert result == 'Error updating category: API error'
        assert context['pending_42'] == [('10 coffee', 5)]

    @patch('spendings.update_last_spending_category')
    def test_sample_responses_category_selection(self, mock_update):
        """Test category selection processing"""
        mock_update.return_value = "Category updated"
        result = responses.sample_responses("🛒 Продукты")
        mock_update.assert_called_once_with("🛒 Продукты")
        assert "Category updated" in result

    @patch('spendings.get_report')
    def test_sample_responses_report_request(self, mock_report):
        """Test report request processing"""
        mock_report.return_value = "Daily report generated"
        result = responses.sample_responses("📊 День")
        mock_report.assert_called_once_with("📊 День")
        assert "Daily report generated" in result

    @patch('spendings.get_total_amount')
    def test_sample_responses_total_request(self, mock_total):
        """Test total balance request processing"""
        mock_total.return_value = "€ 1000.00"
        result = responses.sample_responses("💰💰💰  Сколько у нас всего денег 💰💰💰")
        mock_total.assert_called_once()
        assert "€ 1000.00" in result

    def test_sample_responses_unrecognized_message(self):
        """Test unrecognized message handling"""
        result = responses.sample_responses("some random message")
        assert "I don't understand you" in result

    def test_sample_responses_unexpected_error(self):
        """Test unexpected error handling"""
        with patch('spendings.save_spending', side_effect=Exception("Unexpected")):
            result = responses.sample_responses("10.50 coffee")
            assert "Error saving spending" in result


class TestSpendings:
    """Test cases for Google Sheets operations in spendings.py"""

    @patch('spendings.get_sheet_service')
    def test_save_income_appends_to_income_sheet(self, mock_service):
        result = spendings.save_income('+5000 Вовчик зарплата', datetime(2026, 8, 31, 22, 30, tzinfo=timezone.utc))

        mock_service.return_value.values().append.assert_called_once_with(
            spreadsheetId=spendings.SPREADSHEET_ID,
            range='Income!A1:E',
            valueInputOption='USER_ENTERED',
            body={'values': [[2026, 'sep', '01.09.2026 00:30:00', 5000.0, "'Вовчик зарплата"]]}
        )
        assert result == 'Income saved successfully.'

    @pytest.mark.parametrize('text', ['+', '+0 test', '+-1 test', '+abc test', '+10', '+1 test\n+2 test'])
    @patch('spendings.get_sheet_service')
    def test_save_income_rejects_invalid_input(self, mock_service, text):
        assert 'Please' in spendings.save_income(text, datetime.now(timezone.utc))
        mock_service.assert_not_called()

    @patch('spendings.get_sheet_service')
    def test_save_income_decimal_and_literal_comment(self, mock_service):
        spendings.save_income('+12,50 =1+1', datetime(2026, 1, 1, tzinfo=timezone.utc))
        values = mock_service.return_value.values().append.call_args.kwargs['body']['values']
        assert values[0][3:] == [12.5, "'=1+1"]

    @patch('spendings.get_sheet_service')
    def test_save_income_numeric_comment_is_text(self, mock_service):
        spendings.save_income('+10 123', datetime(2026, 1, 1, tzinfo=timezone.utc))
        values = mock_service.return_value.values().append.call_args.kwargs['body']['values']
        assert values[0][4] == "'123"

    @patch('spendings.get_sheet_service', side_effect=RuntimeError('connection failed'))
    def test_save_income_reports_uncertain_failure(self, mock_service):
        result = spendings.save_income('+10 test', datetime.now(timezone.utc))
        assert 'Check the sheet before retrying' in result

    @patch('spendings.get_sheet_service')
    def test_get_total_amount_success(self, mock_service):
        """Test successful total amount retrieval"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        mock_sheet.values().get().execute.return_value = {'values': [['1234.56']]}

        result = spendings.get_total_amount()
        assert "€ 1234.56" in result

    @patch('spendings.get_sheet_service')
    def test_get_total_amount_no_values(self, mock_service):
        """Test total amount with no values"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        mock_sheet.values().get().execute.return_value = {}

        result = spendings.get_total_amount()
        assert "€ 0.00" in result

    @patch('spendings.get_sheet_service')
    def test_save_spending_valid_input(self, mock_service):
        """Test saving valid spending"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        
        # Mock the append result with proper structure
        mock_append_result = Mock()
        mock_append_result.execute.return_value = {
            'updates': {
                'updatedRange': 'Spendings!A5:F5'
            }
        }
        mock_sheet.values().append.return_value = mock_append_result

        result = spendings.save_spending("10.50 coffee")
        assert "Spending saved" in result[0]  # result is a tuple now
        mock_sheet.values().append.assert_called_once()

    def test_save_spending_invalid_amount(self):
        """Test saving with invalid amount"""
        result = spendings.save_spending("invalid coffee")
        assert "Invalid amount" in result

    def test_save_spending_missing_description(self):
        """Test saving with missing description"""
        result = spendings.save_spending("10.50")
        assert "Please provide both amount and description" in result

    @patch('spendings.get_sheet_service')
    @patch('spendings.load_data_from_google_sheets')
    def test_get_report_daily(self, mock_load, mock_service):
        """Test daily report generation"""
        import pandas as pd

        # Mock dataframe
        mock_df = pd.DataFrame({
            'date': [datetime.now()],
            'category': ['Test'],
            'sum': [10.50],
            'comment': ['coffee'],
            'month': ['01 january'],
            'year': ['2026']
        })
        mock_load.return_value = mock_df

        result = spendings.get_report("📊 День")
        assert "Test" in result
        assert "10.5" in result

    @patch('spendings.get_sheet_service')
    def test_update_last_spending_category_success(self, mock_service):
        """Test successful category update"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        mock_sheet.values().get().execute.return_value = {'values': [['header'], ['data']]}

        result = spendings.update_last_spending_category("🛒 Продукты")
        assert "Category updated" in result

    def test_update_last_spending_category_empty_text(self):
        """Test category update with empty text"""
        result = spendings.update_last_spending_category("")
        assert "Please provide a valid category" in result

    @pytest.mark.parametrize('values', [[], [[]], [['', '', '', '', '']]])
    @patch('spendings.get_sheet_service')
    def test_update_category_does_not_restore_deleted_pending_spending(self, mock_service, values):
        sheet = mock_service.return_value
        sheet.values().get.return_value.execute.return_value = {'values': values}
        result = spendings.update_last_spending_category('🛒 Продукты', 5)
        assert result == 'No spending to update'
        sheet.values().get.assert_called_once_with(spreadsheetId=spendings.SPREADSHEET_ID, range='Spendings!A5:E5')
        sheet.values().update.assert_not_called()

    @patch('spendings.get_sheet_service')
    def test_update_category_for_existing_pending_spending(self, mock_service):
        sheet = mock_service.return_value
        sheet.values().get.return_value.execute.return_value = {'values': [['2026', '01 january', 'date', '10', 'coffee']]}
        assert spendings.update_last_spending_category('🛒 Продукты', 5) == 'Category updated for the spending'
        assert sheet.values().update.call_args.kwargs['range'] == 'Spendings!F5'

    @patch('spendings.get_sheet_service')
    def test_delete_last_spending_success(self, mock_service):
        """Test successful spending deletion"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        mock_sheet.values().get().execute.return_value = {'values': [['header'], ['data']]}

        result = spendings.delete_last_spending()
        assert "deleted successfully" in result
        assert mock_sheet.values().update.call_args.kwargs['range'] == 'Spendings!A2:F2'

    @patch('spendings.get_sheet_service')
    def test_delete_last_spending_no_entries(self, mock_service):
        """Test deletion when no entries exist"""
        mock_sheet = Mock()
        mock_service.return_value = mock_sheet
        mock_sheet.values().get().execute.return_value = {'values': [['header']]}

        result = spendings.delete_last_spending()
        assert "No spending entries to delete" in result

    @patch('spendings.get_sheet_service')
    def test_delete_last_income_only_clears_last_income_row(self, mock_service):
        sheet = mock_service.return_value
        sheet.values().get.return_value.execute.return_value = {
            'values': [['year', 'month', 'date', 'sum', 'comment'], ['2026'], ['2026']]
        }

        result = spendings.delete_last_income()

        sheet.values().get.assert_called_once_with(spreadsheetId=spendings.SPREADSHEET_ID, range='Income!A:E')
        sheet.values().update.assert_called_once_with(
            spreadsheetId=spendings.SPREADSHEET_ID,
            range='Income!A3:E3',
            valueInputOption='USER_ENTERED',
            body={'values': [['', '', '', '', '']]}
        )
        assert result == 'Last income entry deleted successfully'

    @pytest.mark.parametrize('values', [[], [['year', 'month', 'date', 'sum', 'comment']]])
    @patch('spendings.get_sheet_service')
    def test_delete_last_income_no_entries(self, mock_service, values):
        sheet = mock_service.return_value
        sheet.values().get.return_value.execute.return_value = {'values': values}

        assert spendings.delete_last_income() == 'No income entries to delete'
        sheet.values().update.assert_not_called()

    @patch('spendings.get_sheet_service', side_effect=RuntimeError('connection failed'))
    def test_delete_last_income_api_error(self, mock_service):
        assert 'Error deleting income' in spendings.delete_last_income()

    def test_get_current_date(self):
        """Test current date retrieval"""
        result = spendings.get_current_date()
        assert 'day' in result
        assert 'month' in result
        assert 'year' in result
        assert result['year'] == '2026'  # Based on context

    def test_get_day_abbreviation(self):
        """Test day abbreviation function"""
        assert spendings.get_day_abbreviation('Monday') == 'пн'
        assert spendings.get_day_abbreviation('Invalid') == 'Invalid'


class TestIntegration:
    """Integration tests combining multiple components"""

    @patch('spendings.save_spending')
    @patch('spendings.get_sheet_service')
    def test_full_spending_workflow(self, mock_service, mock_save):
        """Test complete spending workflow"""
        mock_save.return_value = "Spending saved. Don't forget to choose Category"

        # Simulate user input
        result = responses.sample_responses("25.99 groceries")
        assert "Spending saved" in result

        # Simulate category selection
        with patch('spendings.update_last_spending_category') as mock_update:
            mock_update.return_value = "Category updated"
            result = responses.sample_responses("🛒 Продукты")
            assert "Category updated" in result

    def test_error_propagation(self):
        """Test error handling across components"""
        with patch('spendings.save_spending', side_effect=Exception("DB Error")):
            result = responses.sample_responses("10.50 coffee")
            assert "Error saving spending" in result


if __name__ == "__main__":
    pytest.main([__file__])