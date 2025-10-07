# -*- coding: utf-8 -*-
from odoo import models, fields, api
import re
import xmlrpc.client

class AccountAccount(models.Model):
    _inherit = 'account.account'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)
    