# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client

class PurchaseOrder(models.Model):
    _inherit = 'purchase.order.line'

    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)